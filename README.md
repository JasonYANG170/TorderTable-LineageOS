# TorderTable-LineageOS

Torder R10D 平板的 LineageOS 21 适配和镜像打包工程，提供 GApps 和 Vanilla 两种构建目标。

## 设备信息

- 处理器为 Rockchip RK3566，内存为 4 GB LPDDR3。
- 内置 800 × 1280 DSI 屏幕。
- LineageOS 21 基于 Android 14，设备适配复用 R10D 的启动链和厂商组件。

## 构建

### GitHub Actions

手动运行 **Prepare pinned LineageOS GSI**。工作流从锁定的上游地址下载 GApps 和 Vanilla GSI，检查压缩包与展开后的系统镜像，产出 `lineageos-gapps-system.img.zst` 和 `lineageos-vanilla-system.img.zst`。用 `zstd -d` 解压后，将得到的系统分区交给本地打包流程。

### 本地打包

在 Linux 或 WSL Ubuntu 中按下文导出 R10D 板级输入。GSI 下载地址和版本信息见 `build/versions.json`。脚本默认下载锁定版本，也可以用 `--system /path/to/system.img` 传入对应版本已解压的 GSI。

~~~bash
python3 build/package.py --rom lineageos --variant vanilla \
  --inputs build/local-inputs --out output/lineageos-vanilla

python3 build/package.py --rom lineageos --variant gapps \
  --inputs build/local-inputs --out output/lineageos-gapps
~~~

需要编译系统源码时，使用 `build/compile-system.sh`。固定的上游 manifest 和构建工具版本见 `build/source-lock.json`。将编出的 `system.img` 通过 `--system` 和 `--custom-system` 交给上述打包入口。

## 板级输入

整盘打包需要本机的 boot、vendor、ODM 和分区布局。镜像、厂商二进制和设备专属启动数据由构建者准备。

## 导出板级输入

如果已有本机归档，可在 WSL 中生成打包输入。输入包含设备专属启动数据，请保存在本地。

~~~bash
python3 build/export-inputs.py --workspace /path/to/archive --out build/local-inputs
~~~

## RKDevTool 烧录

- Vanilla 整盘镜像为 `output/lineageos-vanilla/LineageOS/Vanilla/firmware/r10d-lineageos-vanilla-emmc.img`。
- GApps 整盘镜像为 `output/lineageos-gapps/LineageOS/GApps/firmware/r10d-lineageos-gapps-emmc.img`。

先确认平板的 Android 引导程序已解锁。进入 MASKROM 后，在装有 Rockusb 驱动和 Python 3.10+ 的 Windows 上运行对应版本目录中的 `Start_Full.cmd`。它会校验镜像并打开 RKDevTool。确认「下载镜像」页的 `LoaderToDDR` 使用 `0xCCCCCCCC`，整盘 `Image` 使用 `0x00000000`，然后点击「执行」。整盘烧录会覆盖原系统和应用数据。

在打包命令中加入 `--update-img` 可额外生成版本目录下的 `upgrade/update.img`，供「升级固件」页使用。升级包已通过离线解包验证，需另行实机验证。
