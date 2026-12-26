# K20-XNU · Raphael

在 Redmi K20 Pro 尊享版（SM8150，512 GB UFS）上原生运行 iOS 16.5（20F66）。本仓库保存基于 XNU 8796.121.2 的 P1 增量源码、构建工具、测试与真机验证记录。

| 版本 | 实机状态 | 主要内容 |
| --- | --- | --- |
| G7 | 已安装，G6 可回退 | UFS 引导、FD640 GLES、触控、后摄、音频、Wi‑Fi、运动传感器 |
| G8 | RAM 验证后离线封包，尚未安装 | 自动亮度、按需触觉、GL 纹理刷新修复 |
| 第 183、184 版 | 独立诊断 | GNSS 观测、NFC 控制器初始化。尚未取得定位解或读到标签 |

[当前接续点](PROJECT_STATE.md#当前接续点) · [构建与复现](p1/构建与复现.md) · [持续开发机会](p1/持续开发机会.md) · [本机安装与救援](p1/本机安装与救援.md)

## 从干净副本核对补丁

需要 Git、Python 3.9 或更高版本，以及包含固定提交的 [hackios-raphael](https://github.com/yfl520/hackios-raphael/tree/56b4ec4368e3cdfc2131592796d379806f52b82d) Git 仓库。已有本地基座时可省略克隆。

```bash
git clone --no-checkout https://github.com/yfl520/hackios-raphael.git ../hackios-raphael
python3 tools/verify_series.py ../hackios-raphael
```

脚本从固定提交读取受影响文件，在临时目录依次重放 001 至 184，再用 [SHA-256 清单](evidence/p1/patch-series.json) 核对 81 个目标文件、14 个加载器和 79 个内核引用文件。过程离线，无需手机、SDK 或挂载构建卷，原基座工作树保持不变。G7、G8 使用各自冻结的构建输入，完整补丁序列用于核对开发进度。

## 仓库内容

- [p1/patches](p1/patches) 存放编号补丁。[p1/overlays](p1/overlays) 存放单独构建的图形修改。
- [p1/src](p1/src) 存放驱动、用户空间服务、探针和历史版本。[p1/tests](p1/tests) 包含主机测试及需要实验机数据的回归检查。
- [p1/scripts](p1/scripts) 与 [p1/vm](p1/vm) 分别对应 macOS 与 Linux ARM64 构建流程。仓库版统一使用 Linux 示例用户和组 `k20build`，复现前请核对路径和文件权限。

## 构建输入与授权

完整构建需要单独准备系统文件、SDK、板级源码、固件、本机校准和设备绑定记录。仓库不分发可刷写系统、分区备份、账号数据或原始真机日志。安装和救援命令依赖已登记设备及本机恢复集，直接套用到其他手机有数据丢失风险。

[上游许可与出处](licenses/hackios-raphael/NOTICE) 和 [第三方声明](licenses/hackios-raphael/THIRD_PARTY_LICENSES.md) 摘自上述固定提交。各组件沿用相应的许可与文件头声明，另见 [OpenH264 声明](p1/licenses/OpenH264-2.7.0.txt)。
