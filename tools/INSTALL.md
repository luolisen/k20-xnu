# 从源码到本机安装

[返回 README](../README.md) · [构建记录](../p1/构建与复现.md) · [本机救援与中断处理](../p1/本机安装与救援.md#中断和救援)

## 哪一步适合你

| 现有条件 | 可执行范围 |
| --- | --- |
| 只有电脑 | 校验全部补丁、生成五种源码树、运行主机测试 |
| 有原 Android、已解锁和 root 的同布局 512 GB Raphael | 在上一步基础上做只读匹配、建立自有备份和板级输入 |
| 已有完整 SDK、板级编译环境和本机固件 | 按下文分阶段构建、RAM 调试和试启动。需要工程调试，仓库没有提供全部外部依赖的自动安装 |
| 同一台 Mac 已有本机初装包和子包、完整试启动记录、恢复集 | 先离线查看写入计划，确认备份后按首次安装步骤操作 |
| 已经运行本项目的持久化系统 | 跳过初装，按[本机安装与救援](../p1/本机安装与救援.md)核对当前事务、活动槽和恢复集 |

**目前可独立复现到源码和主机测试。** 第一台实验机已完成实际安装、更新和回退验证中的多项检查。新发布的源树生成工具已验证五种配置，分区工具使用原机备份离线回放，安装入口用历史初装包验证至计划阶段。新入口尚未在第二台手机上完成 Android 采集和实际写入。下文是开发者分段操作指南，各段均有外部输入，不能整页一次粘贴执行。

## 1. 主机与基座

使用 Bash，命令从本仓库根目录执行。源码检查不要求固定路径。完整构建沿用原机的目录约定，部分主机和虚拟机脚本仍固定使用 ExStorage。使用全新的工作目录，保留旧的构建卷和恢复集。

| 输入 | 本项目的配置 |
| --- | --- |
| 主机 | Apple Silicon Mac、FileVault、Xcode 命令行工具、Python 3.12、Git、Clang、LLD、Bash、ADB、Fastboot、dtc、zstd、7z、独立编译工具及 iPhoneOS16.5.sdk |
| 虚拟机 | Ubuntu 26.04 ARM64，Parallels VM 名 `Ubuntu26.04`，示例用户与组 `k20build`。共享目录需对应 `/media/psf/ExStorage/k20-xnu-p1` |
| 文件系统 | 工作区 `/Volumes/ExStorage/k20-xnu-p1`，系统树使用独立的区分大小写 APFS 卷 `/Volumes/K20P1Build`。本机私有目录 `~/Library/Application Support/K20-XNU/private`，权限 0700 |
| iOS | 自行准备 iPhone10,3 / iPhone10,6 的 16.5（20F66）IPSW，保存为 `$W/downloads/iPhone10_16.5_20F66.ipsw`。大小 6,165,698,198 字节，SHA-256 为 `c1091c401f67e3aa7cdfeb2cc19e6c79be3c957aae4e097a019e9ccea07d52f2` |
| 手机 | 仅验证过 Redmi K20 Pro 尊享版 512 GB、原 Android 14、F2FS userdata、原机已有可用的 TWRP recovery。已解锁，ADB 可用 su。其他容量、相似型号、其他 ROM 或 recovery 需重新适配 |

先按 [README](../README.md#快速复现) 克隆两个仓库。下面示例选择完整开发头，用于开发和全序列校验。要复原旧版内核源树，换用新目录和对应 `--profile`。`check-series.py` 依赖完整开发树及已挂载的 userland，旧版核对用 `prepare_sources.py` 的版本摘要。

```bash
set -euo pipefail
umask 077
export K20_WORK=/Volumes/ExStorage/k20-xnu-p1
test -d /Volumes/ExStorage
mkdir -p "$K20_WORK"/{src,cache,downloads,logs,tmp,vm,out,tools}
python3 tools/prepare_sources.py ../hackios-raphael "$K20_WORK/src/raphael" --profile dev
git clone https://github.com/HeliumStudio-Dev/hackios-xnu-kernel.git "$K20_WORK/src/helium"
git -C "$K20_WORK/src/helium" checkout --detach 57722468a3774e2ec60017705ec356ae9b31f40e
bash "$K20_WORK/src/helium/devices/raphael/uefi/apply.sh"
source p1/scripts/env.sh
test "$(git -C "$M" rev-parse HEAD)" = e51cd877e31c8fbb322032dc4cb6715e83d25ad3
test "$(git -C "$M/Binaries" rev-parse HEAD)" = a1501e0c2e642d6ac0d8f52c85af2a67b75a7799
test "$(git -C "$M/Mu_Basecore" rev-parse HEAD)" = cfb93724a06ff86ff5ba971413368a7809ee42a5
```

若 Bash 环境开启了 `nounset`，进入使用上游工具链的后续脚本前请检查其环境变量。使用 Helium 的 [Raphael 板级补丁](https://github.com/HeliumStudio-Dev/hackios-xnu-kernel/tree/57722468a3774e2ec60017705ec356ae9b31f40e/devices/raphael/uefi)，避免漏掉 BootShim、启动管理器和平台配置。确认 `git submodule status --recursive` 无缺失。每次打开新的终端先进入仓库并 `source p1/scripts/env.sh`。

## 2. 确认目标与留存恢复材料

仅连接一台手机，保持 Android 已启动，先独立备份个人数据并确认可恢复。先运行只读检查。检查通过只说明 GPT 和 Android 别名与已知布局一致，后续仍需验证 XBL、DT、固件、原 boot 和 recovery。

```bash
python3 tools/raphael_layout.py --android
python3 tools/raphael_layout.py --android --save
```

工具检查设备代号、root、解锁状态、六个 LUN 和两份 GPT 的 CRC、容量、分区边界、别名及内核几何。仅当布局摘要匹配时 `--save` 才在本机生成 `evidence/android-gpt.tsv` 和 `evidence/android-gpt-checks.json`。两份文件已被 Git 忽略。存在不一致时停止。不要修改摘要、套别人的分区表或重分区以迎合检查。

以下步骤从原机读取私有资料。存放在加密介质上，另保留一份独立副本。未完成备份前不要尝试修改 boot 或 userdata。原机所在 Mac 的设备绑定与其他手机隔离，勿删除旧设备的 `.target` 或覆盖旧档案。

```bash
source p1/scripts/env.sh
python3 p1/scripts/snapshot.py
python3 p1/scripts/gpt.py
python3 p1/scripts/backup_metadata.py
python3 p1/scripts/firmware.py
python3 p1/scripts/board_refs.py
python3 p1/scripts/rtc.py
python3 tools/raphael_layout.py --backup "$HOME/Library/Application Support/K20-XNU/private/pre-p1/gpt"
```

应保留 boot、recovery、DTB/DTBO、六对 GPT、metadata、persist、fsg、fsc、modemst 和原机校准等资料。`--backup` 只核对已保存的 GPT，无法确认当前手机、别名和其他备份。此阶段还未保存完整 userdata。

## 3. 编译、组装和 RAM 验证

外部依赖包括 [基座构建工具及组件](https://github.com/yfl520/hackios-raphael/blob/56b4ec4368e3cdfc2131592796d379806f52b82d/docs/BUILD.md)、iOS SDK、Mesa 与 ath10k 构建输入、Mu 子模块、板级配置和设备固件。基座文档中的 Linux 编译流程与 P1 的 Mac + ARM64 VM 分工不同，请以各脚本输入检查为准。不要混用基座自带的双系统安装器和 P1 的 userdata 布局。

| 阶段 | 入口和验收 |
| --- | --- |
| 工具 | [tools-mac.py](../p1/scripts/tools-mac.py) 处理固定版本工具，检查 `$W/tools/bin` 和 `$S/xnu-deps`。按 [vm](../p1/vm) 下的 setup、unpack、python、run-build 准备 ARM64 环境。VM 脚本与两个 Mu 源码归档需先放到各自约定位置 |
| 主板与 UEFI | [board.py](../p1/scripts/board.py) 交叉核对原机 DTB、DTBO、内存描述和实际硬件。[stage-uefi.sh](../p1/scripts/stage-uefi.sh) 准备 VM 输入。核对 BootShim 与 FD，不能替换成其他 SM8150 板级产物 |
| 系统和内核 | [system-inputs.sh](../p1/scripts/system-inputs.sh) 校验 IPSW 和成员，准备区分大小写的系统树。[build-wifi.sh](../p1/scripts/build-wifi.sh) 处理无线对象。全序列内核使用 [kernel.sh](../p1/scripts/kernel.sh) 及唯一日志标签，依赖已准备的用户空间脚本、板级和 IPA 输入 |
| 用户空间 | 见[组装与验证命令](../p1/构建与复现.md#更换系统输入或重做用户空间)。分别核对 root、system、system-radio 及对应 APFS 的校验记录。G8 另用 `bash p1/scripts/build-gl.sh refresh`，只生成库后还需候选组装与 RAM 验证 |
| 临时启动 | [pack_ram.py](../p1/scripts/pack_ram.py) 封装并反解验证。[ram.py](../p1/scripts/ram.py) 管理临时启动与停止。观察 SpringBoard、触控、图形、热状态及正常卸载，保存本次 run。原生 Fastboot 与 xnuloader 的命令集不同 |
| 本地存储验证 | [offline_file.py](../p1/scripts/offline_file.py) 在 Android 上创建受保护的试验文件，经过 F2FS 审核再启动。使用 `create` 输出的文件号执行 `audit --file "$FILE"` 和 `boot --file "$FILE"`，检查文件边界、回读、fsck、原 boot 和 recovery 及返回 Android 的记录 |

以上是分阶段入口。原实验机的编译缓存、VM 归档、历史证据和冻结的用户空间目录不随仓库提供。任何缺失都需要用当前设备和授权输入重新生成。`clean_kernel.py`、`clean_apfs.py` 等用于已有包的独立复核，无法从一个历史包号下载其内容。

## 4. 准备两代安装包

仅在成功返回 Android、原机 TWRP 可用、完整恢复环境已准备后继续。`store_layout.py` 在 Mac 生成 HFSX 种子。`recovery_archive.py` 会临时重启到原机恢复环境并归档 Android 有效块。必须取得完整 `manifest.json` 和回读校验，只有 `--map-only` 的结果不够。保留归档编号为 `ROLLBACK`。确认主机私有存储有足够空间，稀疏文件的逻辑大小可达数百 GiB。

```bash
python3 p1/scripts/store_layout.py
python3 p1/scripts/recovery_archive.py
```

以本机成功的 UFS 文件试验启动号 `TRIAL_A` 制作首包，记下命令实际输出的 UTC 包号为 `A`。按对应子代准备并验证第二套内核、镜像和试验，记录 `TRIAL_B`。不要将试验号、包号和恢复集号互换。下面每条命令运行前都要先设置其所需变量。

```bash
python3 p1/scripts/store_package.py build --from-trial "${TRIAL_A:?}"
# 记录生成的 A，准备好子代输入并通过相应试验后再继续
python3 p1/scripts/store_package.py build --parent "${A:?}" --from-trial "${TRIAL_B:?}"
# 记录生成的 B
python3 p1/scripts/store_package.py verify --run "$A"
python3 p1/scripts/store_package.py verify --run "${B:?}"
python3 p1/scripts/store_replay.py "$A" "${ROLLBACK:?}" --update "$B"
```

初装 A 必须是第 1 代槽 0，B 必须是同一设备、同一存储 ID 的第 2 代槽 1。完整演练在 Mac 普通文件中执行。接下来的两项会临时重启设备，逐项等到返回 Android。第一项要求未激活设备拒绝进入系统，第二项只在恢复环境的临时内存中回传测试数据。

```bash
python3 p1/scripts/store_rehearse.py "$A"
python3 p1/scripts/store_probe.py "$A" "$ROLLBACK"
```

## 首次安装

**已有持久化系统请跳过。** 先在 Mac 核对同一台设备的安装包、备份、试启动记录和恢复传输记录。此命令不访问手机。

```bash
python3 tools/install_local.py "${A:?}" "${B:?}"
```

应依次看到 boot、system、seed、record。任何校验异常均应修复输入并重做相应验证。请勿手写 rehearsal.json、probe.json，或跳过设备匹配。

> [!WARNING]
> 下一条命令会重启手机并替换 Android boot 与 userdata，清除原 Android 用户数据。确认已经验证独立备份、恢复手段、供电和 USB 连接。只接目标设备，关闭其他 ADB、Fastboot 和串口工具。保持终端运行。

```bash
python3 tools/install_local.py "${A:?}" "${B:?}" --install
```

入口重新校验本地计划、在线 GPT、设备身份、备份、电量和温度，要求交互确认后调用原安装器。安装器再次冻结当前 Android 数据、演练恢复、核对设备再按顺序写入，最后激活。B 留作后续升级。请保存最终恢复集编号、事务和启动日志。首启核对启动计数及 SpringBoard，测试触控、关机、卸载、再启动和数据保留。

## 失败和回退

- **写入前失败**　保留原系统和错误记录。检查机型、F2FS、XBL、TWRP、固件来源、备份权限及包的代际关系。
- **传输中断或回执不明**　保持现场，保留事务目录和加载器日志。先核对最后一次成功的写入、回读及激活状态，见[中断和救援](../p1/本机安装与救援.md#中断和救援)。不要直接重跑初装或覆盖唯一的恢复集。
- **已进入 iOS**　用对应包号和本次 run 正常结束监视或请求同步卸载。切换系统槽与恢复 Android 是两种不同操作，后者需要这台设备实际安装时的最终冻结归档。参见[运行与退出](../p1/本机安装与救援.md#运行退出监视和冷重启)。
