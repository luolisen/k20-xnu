//! Translate an old AIR sampler operand only when the intrinsic signature identifies
//! a sampler and its constant-space pointer comes from a tagged, one-word i64.
//! Keep dynamic samplers, ordinary pointers and current AIR globals unchanged.
use super::rewrite::invariant;
use crate::abi::{SamplerState, StaticSampler};
use crate::budget::Meter;
use crate::error::{AbiError, Error, InputError, InputErrorKind, Location};
use crate::intrinsics::{HandleKind, Operand};
use crate::ir::{
    AddrSpace, Body, Callee, CastOp, Const, ConstExpr, ConstId, Constant, Global, Idx, InstId,
    InstKind, Linkage, ModuleParts, Type, TypeId, Value,
};

fn immediate(body: &Body, parts: &ModuleParts, arg: Value) -> Option<(TypeId, ConstId, u64)> {
    let (pointer, source) = match arg {
        Value::Const(id) => {
            let constant = parts.consts.get(id)?;
            let Const::Expr(ConstExpr::Cast {
                op: CastOp::IntToPtr,
                ops: [src],
            }) = constant.value
            else {
                return None;
            };
            (constant.ty, src)
        }
        Value::Inst(id) => {
            let inst = body.insts.get(id)?;
            let InstKind::Cast {
                op: CastOp::IntToPtr,
                v: Value::Const(src),
            } = inst.kind
            else {
                return None;
            };
            (inst.ty, src)
        }
        _ => return None,
    };
    if !matches!(
        parts.types.get(pointer)?,
        Type::Ptr {
            space: AddrSpace::Constant
        }
    ) {
        return None;
    }
    let c = parts.consts.get(source)?;
    let Const::Int(word) = c.value else {
        return None;
    };
    if !matches!(parts.types.get(c.ty)?, Type::Int(64)) || word >> 63 != 1 {
        return None;
    }
    Some((pointer, source, word))
}

fn materialize(
    parts: &mut ModuleParts,
    states: &mut Vec<StaticSampler>,
    pointer: TypeId,
    source: ConstId,
    word: u64,
    m: &mut Meter,
) -> Result<ConstId, Error> {
    let state = SamplerState::from_words([word, 0]).ok_or_else(|| {
        InputError::new(
            InputErrorKind::Abi(AbiError::BadSamplerState),
            Location::module(),
        )
    })?;
    // Preserve first-use order. The interner gives identical i64s the same ID.
    for s in states.iter() {
        m.tick(1)?;
        if parts.globals.get(s.global).and_then(|g| g.init) == Some(source) {
            return parts.consts.intern(
                Constant {
                    ty: pointer,
                    value: Const::GlobalAddr(s.global),
                },
                m,
            );
        }
    }
    let value_ty = parts
        .consts
        .get(source)
        .ok_or_else(|| invariant("sampler word"))?
        .ty;
    let mut suffix = parts.globals.len();
    let name = loop {
        m.tick(1)?;
        let candidate = format!("__p1_air_sampler_{suffix}");
        if parts.symbols.lookup(candidate.as_bytes()).is_none() {
            break parts.symbols.intern(candidate.as_bytes(), m)?;
        }
        suffix = suffix
            .checked_add(1)
            .ok_or_else(|| invariant("sampler symbol count"))?;
    };
    let global = parts.globals.push(
        Global {
            name,
            value_ty,
            space: AddrSpace::Constant,
            constant: true,
            init: Some(source),
            externally_initialized: false,
            linkage: Linkage::Internal,
            visibility: Default::default(),
            unnamed_addr: Default::default(),
            align: None,
            section: None,
        },
        m,
    )?;
    m.reserve(states, 1)?;
    states.push(StaticSampler { global, state });
    parts.consts.intern(
        Constant {
            ty: pointer,
            value: Const::GlobalAddr(global),
        },
        m,
    )
}

pub(super) fn expand(
    mut body: Body,
    parts: &mut ModuleParts,
    m: &mut Meter,
) -> Result<(Body, Vec<StaticSampler>), Error> {
    let mut states = Vec::new();
    for index in 0..body.insts.len() {
        m.tick(1)?;
        let id = InstId::from_index(index).ok_or_else(|| invariant("sampler instruction"))?;
        let Some(InstKind::Call(call)) = body.insts.get(id).map(|i| &i.kind) else {
            continue;
        };
        let Callee::Air { op, .. } = call.callee else {
            continue;
        };
        for (at, kind) in op.signature().params().iter().enumerate() {
            if *kind != Operand::Handle(HandleKind::Sampler) {
                continue;
            }
            let Some(InstKind::Call(call)) = body.insts.get(id).map(|i| &i.kind) else {
                return Err(invariant("sampler call"));
            };
            let arg = *call
                .args
                .get(at)
                .ok_or_else(|| invariant("sampler argument"))?;
            let Some((pointer, source, word)) = immediate(&body, parts, arg) else {
                continue;
            };
            let handle = materialize(parts, &mut states, pointer, source, word, m)?;
            let Some(InstKind::Call(call)) = body.insts.get_mut(id).map(|i| &mut i.kind) else {
                return Err(invariant("sampler call edit"));
            };
            *call
                .args
                .get_mut(at)
                .ok_or_else(|| invariant("sampler slot"))? = Value::Const(handle);
        }
    }
    Ok((body, states))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::budget::Budget;
    use crate::ir::Inst;

    #[test]
    fn tagged_word_preserves_state_and_reuses_storage() {
        let mut m = Meter::new(&Budget::default());
        let mut p = ModuleParts::default();
        let i64t = p.types.intern(Type::Int(64), &mut m).unwrap();
        let ptr = p
            .types
            .intern(
                Type::Ptr {
                    space: AddrSpace::Constant,
                },
                &mut m,
            )
            .unwrap();
        let word = 0x8000_0000_0000_0a49;
        let src = p
            .consts
            .intern(
                Constant {
                    ty: i64t,
                    value: Const::Int(word),
                },
                &mut m,
            )
            .unwrap();
        let arg = p
            .consts
            .intern(
                Constant {
                    ty: ptr,
                    value: Const::Expr(ConstExpr::Cast {
                        op: CastOp::IntToPtr,
                        ops: [src],
                    }),
                },
                &mut m,
            )
            .unwrap();
        let mut b = Body::default();
        let inst = b
            .insts
            .push(
                Inst {
                    ty: ptr,
                    kind: InstKind::Cast {
                        op: CastOp::IntToPtr,
                        v: Value::Const(src),
                    },
                },
                &mut m,
            )
            .unwrap();
        assert_eq!(immediate(&b, &p, Value::Const(arg)), Some((ptr, src, word)));
        assert_eq!(immediate(&b, &p, Value::Inst(inst)), Some((ptr, src, word)));
        let mut states = Vec::new();
        let handle = materialize(&mut p, &mut states, ptr, src, word, &mut m).unwrap();
        assert_eq!(
            materialize(&mut p, &mut states, ptr, src, word, &mut m).unwrap(),
            handle
        );
        assert_eq!(states.len(), 1);
        assert_eq!(
            states[0].state,
            SamplerState::from_words([word, 0]).unwrap()
        );
        assert_eq!(p.globals.get(states[0].global).unwrap().init, Some(src));
        assert!(immediate(&b, &p, Value::Const(handle)).is_none());
        assert!(materialize(&mut p, &mut states, ptr, src, word | (1 << 60), &mut m).is_err());
        assert_eq!(p.globals.len(), 1);
    }
}
