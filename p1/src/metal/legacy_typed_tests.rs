//! Verify that a legacy typed pointer to an i64 sampler in constant space keeps
//! its original pointee even when the front end erases the pointer type.
use super::codes;
use super::tests::{block, decode, stream};
#[test]
fn raphael_typed_sampler_pointer() {
    let bytes = stream(2, 0, b"", |w| {
        block(
            w,
            codes::TYPE_BLOCK,
            &[(1, vec![2]), (7, vec![64]), (8, vec![0, 2])],
        );
    });
    let t = decode(&bytes).unwrap();
    assert_eq!(t.types.pointee(1), Some(0));
    assert_eq!(t.types.pointee(0), None);
}
