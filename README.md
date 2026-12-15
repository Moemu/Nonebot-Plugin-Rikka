<div align=center>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://erika.snowy.moe/v1/banner/Moemu/Nonebot-Plugin-Rikka.webp?accent=auto&amp;meta=full_name%2Cstars%2Cforks%2Cissues%2Crelease%2Clast_updated" />
    <img width="100%" src="https://erika.snowy.moe/v1/banner/Moemu/Nonebot-Plugin-Rikka.webp?accent=auto&amp;iconPath=assets%2Fgrokbot-icon-transparent.png&amp;theme=light&amp;meta=full_name%2Cstars%2Cforks%2Cissues%2Crelease%2Clast_updated" alt="Nonebot-Plugin-Rikka Banner" />
  </picture>
  <h1 align="center">Nonebot-Plugin-Rikka</h1>
  <p align="center">NoneBot2 舞萌DX / 中二节奏查询成绩插件</p>
</div>

<div align=center>
  <a href="#关于️"><img src="https://img.shields.io/github/stars/Moemu/Nonebot-Plugin-Rikka" alt="Stars"></a>
  <a href="https://pypi.org/project/Nonebot-Plugin-Rikka/"><img src="https://img.shields.io/pypi/v/Nonebot-Plugin-Rikka" alt="PyPI Version"></a>
  <a href="https://pypi.org/project/Nonebot-Plugin-Rikka/"><img src="https://img.shields.io/pypi/dm/Nonebot-Plugin-Rikka" alt="PyPI Downloads" ></a>
  <a href="https://nonebot.dev/"><img src="https://img.shields.io/badge/nonebot-2-red" alt="nonebot2"></a>
  <a href="#"><img src="https://img.shields.io/badge/Code%20Style-Black-121110.svg" alt="codestyle"></a>
  <a href="https://qm.qq.com/q/y1gC9PU4IU"><img src="https://img.shields.io/badge/QQ群-Nightcord-purple" alt="QQ Group"></a>
</div>

## 功能🪄

✅ 支持游戏: 舞萌DX(Ver.CN 1.55+), 中二节奏

✅ 支持数据源: [落雪咖啡屋(舞萌DX, 中二节奏)](https://maimai.lxns.net/), [水鱼查分器(舞萌DX)](https://www.diving-fish.com/maimaidx/prober/)

✅ 支持功能:
  - 舞萌DX: Best 50 / Recent 50 / ALL PERFECT 50 / 游玩次数 Top-50 / 拟合系数 Top-50, 指定条件下的乐曲列表，牌子进度，曲目信息查询，推分推荐，Rating 趋势等
  - 中二节奏: Best 30 / Recent 50 / ALL PERFECT 50, 指定条件下的成绩列表，曲目信息查询
  - 玄学功能实现：今日运势、计算推分推荐、玩家成分分析
  - 自定义成绩图：自定义背景图、字体等
  - 同步成绩到落雪 / 水鱼查分器

## 指令列表🕹️

带有🚧标志的指令暂不可用或仍在开发中

| 指令                                           | 说明                                          |
| ---------------------------------------------- | --------------------------------------------- |
| **查分器相关**                                 |                                               |
| `.bind lxns\|divingfish`                       | 绑定游戏账号/查分器                           |
| `.unbind lxns\|divingfish\|all`                | 解绑游戏账号/查分器                           |
| `.source lxns\|divingfish`                     | 设置默认查分器                                |
| **舞萌DX**                                     |                                               |
| `.mai b50`                                     | 生成玩家 Best 50                              |
| `.mai ap50`                                    | 生成玩家 ALL PERFECT 50                       |
| `.mai r50`                                     | 生成玩家 Recent 50（需绑定落雪查分器）        |
| `.mai n50`                                     | 获取玩家拟合系数 Top-50                       |
| `.mai pc50`                                    | 生成玩家游玩次数 Top-50                       |
| `.mai minfo <id\|乐曲名称\|别名>`              | 获取乐曲信息                                  |
| `.mai score <id\|乐曲名称\|别名>`              | 获取玩家游玩该乐曲的成绩                      |
| `.mai scorelist <level\|achXX.X\|diff>`        | 获取玩家对应条件的成绩列表                    |
| `.mai random [难度] [等级\|定数]`              | 随机获取一首乐曲（可选难度、等级、定数）      |
| `.alias add <song_id> <别名>`                  | 添加乐曲别名（不会被 update 操作覆盖）        |
| `.alias update`                                | 从落雪查分器更新乐曲别名数据库                |
| `.alias query <id\|乐曲名称\|别名>`            | 查询该歌曲有什么别名                          |
| `.update songs\|alias\|chart`                  | 更新乐曲 / 别名 / 拟合系数数据库              |
| `.trend [周期] [simple\|detailed]`             | 获取玩家的 DX Rating 趋势（需绑定落雪查分器） |
| `.import [divingfish\|lxns\|all] <二维码>`     | 导入游玩次数或同步成绩到查分器                |
| `.今日舞萌`                                    | 获取今日舞萌运势                              |
| `.成分分析`                                    | 获取基于 B100 的玩家成分分析                  |
| `.推分推荐`                                    | 生成随机推分曲目                              |
| `.舞萌状态`                                    | 获取舞萌服务器状态                            |
| `.netupdate [版本]`                            | 查询机台更新事件（更新包清单）                |
| **排卡**                                       |                                               |
| `.排卡 帮助`                                   | 查看排卡指令与快捷关键词                      |
| `.排卡 列表`                                   | 查看本群排卡店铺                              |
| `.排卡 添加 <店铺名>`                          | 添加排卡店铺                                  |
| `.排卡 改名 <店铺名> <新名称>`                 | 修改店铺名称                                  |
| `.排卡 删除 <店铺名>`                          | 删除店铺及其报卡记录                          |
| `.排卡 使用 <店铺名>`                          | 设置本群默认店铺                              |
| `.排卡 别名 <店铺名> <别名>`                   | 为店铺添加别名                                |
| `.排卡 营业时间 <店铺名> <开始> <结束>`        | 设置营业时间，例如 `10:00 23:00`              |
| `.排卡 机台 <店铺名> <类型> <数量>`            | 设置机台类型与数量，数量为 0 时移除           |
| `.排卡 信息 <店铺名>`                          | 查看店铺配置与当前排卡                        |
| `.排卡 报卡 <店铺名> <数量>`                   | 上报排卡数量                                  |
| `.排卡 查卡 [店铺名]`                          | 查询当前排卡                                  |
| `.排卡 预测 [店铺名]`                          | 查看基于历史报卡的排卡趋势预测                |
| `几卡` / `<店铺别名>几卡`                      | 快捷查卡（无需 `@bot`）                       |
| `<店铺别名><数量>卡`                           | 快捷报卡，例如 `舞萌3卡`（无需 `@bot`）       |
| **中二节奏**                                   |                                               |
| `.chu b30`                                     | 生成玩家 Best 30                              |
| `.chu r50`                                     | 生成玩家 Recent 50                            |
| `.chu ap30`                                    | 生成玩家 ALL PERFECT 30                       |
| `.chu minfo <id\|曲名\|别名>`                  | 获取乐曲信息                                  |
| `.chu score <id\|曲名\|别名>`                  | 获取玩家游玩该乐曲的成绩                      |
| `.chu scorelist [等级\|定数] [页码]`           | 获取指定条件的成绩列表                        |
| `.chu random`                                  | 随机获取一首乐曲                              |
| **店铺查询**                                   |                                               |
| `.location-mai list [num]`                     | 列出前 num 个舞萌店铺                         |
| `.location-mai search <name>`                  | 搜索舞萌店铺                                  |
| `.location-mai subscribe <keyword> [group_id]` | 订阅舞萌店铺变动提醒                          |
| `.location-mai unsubscribe <keyword>`          | 取消订阅舞萌店铺变动提醒                      |
| `.location-mai subs`                           | 查看已订阅的舞萌关键词                        |
| `.location-mai sync`                           | [管理员]手动同步店铺列表                      |
| `.location-chu list [num]`                     | 列出前 num 个中二店铺                         |
| `.location-chu search <name>`                  | 搜索中二店铺                                  |
| `.location-chu subscribe <keyword> [group_id]` | 订阅中二店铺变动提醒                          |
| `.location-chu unsubscribe <keyword>`          | 取消订阅中二店铺变动提醒                      |
| `.location-chu subs`                           | 查看已订阅的中二关键词                        |
| `.location-chu sync`                           | [管理员]手动同步店铺列表                      |

*带前缀的指令需 `@bot` 才可使用；排卡快捷关键词（`几卡`、`舞萌3卡` 等）无需 `@bot`。*

排卡数据按群聊隔离，同一店铺名称在不同群聊中互不共享。每次报卡都会记录时间和数量，用于按周中/周末与营业时段生成排卡趋势预测。

## 安装🪄

你需要一个 Nonebot 项目环境，参考：[快速上手](https://nonebot.dev/docs/quick-start)

1. 安装 `nonebot-plugin-rikka`:

  使用 `nb-cli` 安装(pending):

  ```shell
  nb plugin install nonebot-plugin-rikka
  ```

  使用包管理器安装：

  ```shell
  pip install nonebot-plugin-rikka
  ```

  在 NoneBot 的项目配置文件中追加：

  ```
  plugins = ["nonebot_plugin_rikka"]
  ```

2. 获取静态资源文件：
    本项目的渲染资源使用到了 [Yuri-YuzuChaN/maimaiDX](https://github.com/Yuri-YuzuChaN/maimaiDX) 提供到的文件。
    从 [私人云盘](https://cloud.yuzuchan.moe/f/1bUn/Resource.7z), [OneDrive](https://yuzuai-my.sharepoint.com/:u:/g/personal/yuzu_yuzuchan_moe/EdGUKRSo-VpHjT2noa_9EroBdFZci-tqWjVZzKZRTEeZkw?e=a1TM40) 中下载静态资源文件，并解压到机器人根目录下的 `static` 文件夹中。
    如果服务器更新了新歌但是本地不存在对应的资源文件时，插件会自动获取更新。参考第四小节。
    （注：对于 `nb plugin install` 等非克隆方法搭建的服务，你可能需要复制仓库目录下的 `static` 文件夹到你的机器人根目录下）

3. 配置查分器开发者密钥，参考配置小节获取配置文件格式。你至少需要配置 [落雪咖啡屋(未绑定的首选)](https://maimai.lxns.net/), [水鱼查分器](https://www.diving-fish.com/maimaidx/prober/) 任意一个开发者密钥才可正常使用插件功能。

4. 运行 `python -m playwright install chromium` 来安装 playwright 浏览器环境，用于模拟浏览器请求游戏资源和获取舞萌状态页截图。

5. 启动 Nonebot 项目并根据提示运行数据库迁移脚本

6. 更新乐曲信息：
    使用 SUPERUSER 账号执行指令: `.update songs`（更新本地乐曲信息）, `.update alias`（更新乐曲别名）, `.update chart`（更新乐曲拟合系数等信息）。
    当服务器更新了新歌时建议再跑一次上面的三个指令。

7. （可选）如果需要支持乐曲标签，您需要自行获取来自 [DXRating](https://dxrating.net/search) 的 `combined_tags.json` 并放置在 `static` 文件夹中

## 配置⚙️

使用 `.env` 文件中配置以下内容

| 配置项                         | 说明                                                         | 类型                        | 默认值                                   |
| ------------------------------ | ------------------------------------------------------------ | --------------------------- | ---------------------------------------- |
| `add_alias_need_admin`         | 添加别名需要管理员权限                                       | `bool`                      | `True`                                   |
| `log_level`                    | 接管全局日志时的控制台日志等级；未接管时由 NoneBot 全局配置决定 | `str`                       | `debug`                                  |
| `override_global_logger`       | 是否接管 NoneBot 全局日志处理器（会移除默认处理器并改写全局控制台格式，仅建议单 Rikka Bot 环境开启） | `bool`                      | `False`                                  |
| `static_resource_path`         | 自定义静态资源路径（该目录下至少存在 `mai` 文件夹）          | `str`                       | `static`                                 |
| `lxns_developer_api_key`       | 落雪咖啡屋开发者密钥（两个开发者密钥二选一）                 | `Optional[str]`             | `None`                                   |
| `divingfish_developer_api_key` | 水鱼查分器开发者密钥                                         | `Optional[str]`             | `None`                                   |
| `enable_arcade_provider`       | 启用 Maimai.py 的机台源查询（需要将此值设置为 True 才可以查询 PC 数） | `bool`                      | `False`                                  |
| `maistatus_url`                | 舞萌状态页地址，用于渲染 `.maistatus`                        | `Optional[str]`             | `https://status.snowy.moe/status/maimai` |
| `scorelist_bg`                 | 成绩图背景，建议比例 8:7                                     | `Optional[str]`             | `None`                                   |
| `scorelist_font_main`          | 成绩图主字体文件                                             | `Optional[str]`             | `None`                                   |
| `scorelist_font_color`         | 成绩图默认文字颜色                                           | `tuple[int, int, int, int]` | `(124, 129, 255, 255)`                   |
| `scorelist_font_num`           | 成绩图数字字体文件                                           | `Optional[str]`             | `None`                                   |
| `scorelist_element_opacity`    | 成绩图元素不透明度（0.0 ~ 1.0）                              | `float`                     | `1.0`                                    |
| `enable_subscribe_function`    | 启用机厅列表更新订阅功能（需要平台支持，建议在测试后使用）   | `bool`                      | `False`                                  |

有关 `enable_arcade_provider` 的说明: 部分功能需要连接至游戏服务器才可使用（比如 PC 数获取和水鱼查分器更新），但由于服务器对机房 IP 做出了限制，在部分网络环境下无法与官方服务器通信（使用 `.status` 命令以确认），因此此配置项默认为 `False` 并禁用相关功能。

## 关于🎗️

本项目基于 [MIT License](https://github.com/Moemu/Nonebot-Plugin-Rikka/blob/main/LICENSE) 许可证提供，涉及到再分发时请保留许可文件的副本。除此之外，另有 [Yuri-YuzuChaN/maimaiDX](https://github.com/Yuri-YuzuChaN/maimaiDX) 的许可证副本 [License](./nonebot_plugin_rikka/painters/LICENSE)

本项目的产生离不开下列开发者的支持，感谢你们的贡献：

![[Rikka 的贡献者们](https://github.com/Moemu/Nonebot-Plugin-Rikka/contributors)](https://contrib.rocks/image?repo=Moemu/Nonebot-Plugin-Rikka)

本项目的渲染逻辑 ([painters](./nonebot_plugin_rikka/painters/)) 和资源修改或引用自 [Yuri-YuzuChaN/maimaiDX](https://github.com/Yuri-YuzuChaN/maimaiDX)，感谢上游项目的代码实现和游戏资源整理

本项目的分数查询功能基于 [TrueRou/maimai.py](https://github.com/TrueRou/maimai.py) 提供的框架进行开发，部分机台通信功能参考了某些神秘项目 ~~（我不知道能不能说但是它是开源的如果需要可以私下来找我更新反正阿里嘎多）~~。

<a href="https://www.afdian.com/a/Moemu" target="_blank"><img src="https://pic1.afdiancdn.com/static/img/welcome/button-sponsorme.png" alt="afadian" style="height: 45px !important;width: 163px !important;"></a>

免责声明：

部分服务需要连接至游戏服务器，开发者未使用软件逆向等数据和工具对任何游戏文件进行分析。本服务可能存在未知的逻辑错误，可能会导致潜在的风险如数据丢失、系统崩溃等，由用户自行决定是否下载、使用本服务。如果启用了 `enable_arcade_provider` 并使用了相关服务，则说明您已同意这一点。

Star History：

[![Star History Chart](https://api.star-history.com/chart?repos=Moemu/Nonebot-Plugin-Rikka&type=date&legend=top-left&sealed_token=0p6jT1EJyQqUZFHrr-gha-YqvkxcJtOVDJ9Os7kp9DJJRK4oJDisyrQ-ZSu6-zDzyWV2lEQ6p2aaV8QZE3U1HfCYxrslz2gm3Uij_ln7QYwQwk2Bssa6Kp3KHHJ3dV4ceL7QCqpMSR8JIytRHjBG5xo-zzqsAFzmXlJu-vsGZ4dgrjQBFwa__3-gueme)](https://www.star-history.com/?type=date&repos=Moemu%2FNonebot-Plugin-Rikka)
