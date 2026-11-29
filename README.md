# TorderTable-LineageOS

Torder R10D 平板的 LineageOS 21 适配和镜像打包工程，提供 GApps 和 Vanilla 两种构建目标。

## 设备信息

- 处理器为 Rockchip RK3566，内存为 4 GB LPDDR3。
- 内置 800 × 1280 DSI 屏幕。
- LineageOS 21 基于 Android 14，设备适配复用 R10D 的启动链和厂商组件。

## 构建

### GitHub Actions

手动运行 **Prepare pinned LineageOS GSI**。工作流从锁定的上游地址下载 GApps 和 Vanilla GSI，检查压缩包与展开后的系统镜像，产出 `.img.zst`。R10D 板级整盘封装使用下方的本地流程。

### 本地打包

使用 Linux 或 WSL Ubuntu，从本机准备 R10D 板级输入。GSI 下载地址和版本信息见 `build/versions.json`。打包入口支持预先下载的 GSI，也可按锁定信息下载对应版本。

~~~bash
python3 build/package.py --rom lineageos --variant vanilla \
  --inputs build/local-inputs --out output/lineageos-vanilla

python3 build/package.py --rom lineageos --variant gapps \
  --inputs build/local-inputs --out output/lineageos-gapps
~~~

若需要 Rockchip 升级固件，在打包命令中加入 `--update-img`。固定 GSI 用于 R10D 镜像封装。需要编译系统源码时，使用 `build/compile-system.sh`，固定的上游 manifest 和构建工具版本见 `build/source-lock.json`。

## 板级输入

整盘打包需要本机的 boot、vendor、ODM 和分区布局。镜像、厂商二进制和设备专属启动数据由构建者准备。

## 导出板级输入

如果已有本机归档，可在 WSL 中生成打包输入。输入包含设备专属启动数据，请保存在本地。

~~~bash
python3 build/export-inputs.py --workspace /path/to/archive --out build/local-inputs
~~~
