# 晴知 AirSense

全国城市空气质量与气象数据分析及预测系统。首页集中展示实时空气质量、六项污染物和气象条件，支持查看逐小时趋势、全国排名、未来 24 小时预测、污染等级分布和日均 AQI。

![晴知 AirSense 首页总览 · 宜宾，三排八卡布局](docs/home-overview.png)

图为 2026 年 12 月 27 日的运行截图。实际数据随城市、采集时间和可用来源变化。

## 启动演示

Windows 使用 64 位 Python 3.12 及以上版本，本次实测环境为 Python 3.14。在 GitHub 选择 **Code → Download ZIP** 并完整解压，或使用 Git 克隆仓库。进入含有 manage.py 的文件夹，双击 **start.cmd**，或在项目根目录运行以下命令。

```powershell
.\start.cmd
```

浏览器访问 [晴知首页](http://127.0.0.1:8001/)。启动脚本和不带端口的 `python manage.py runserver` 均使用 8001。若 PyCharm 启动配置中手动指定过端口，请改为 8001 或清空端口参数。临时换端口可用 `.\start.cmd --port 8010`。

首次运行会创建本地数据库。请在[个人中心](http://127.0.0.1:8001/account/)注册或登录本机账号。若忘记本机账号密码，可在本项目根目录执行 `.\.venv\Scripts\python.exe manage.py changepassword 用户名`，按提示在终端输入两次新密码，输入时不回显。修改密码保留收藏和偏好。

从源码包首次启动时，脚本在没有虚拟环境的情况下尝试通过 Windows 的 py 命令创建环境并安装依赖。随后迁移数据库，在无有效记录时联网采集两天全国归档和八个示例城市的气象与空气数据，训练示例模型。首次耗时取决于网络和硬件。网络不可用时保留上次的记录。仅有历史归档的地点不会展示缺少气象输入的相关性分析。

### 手动安装及完整采集

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py collect_public --days 35
.\.venv\Scripts\python.exe manage.py sync_data --days 31 --workers 3
.\.venv\Scripts\python.exe manage.py train_forecast --workers 4
.\.venv\Scripts\python.exe launch.py
```

可以给最后两条数据命令附加 `--cities 北京,南京,上海` 缩小范围。采集依赖外部站点的可用性与限额。大范围运行前先检查各来源使用条款。自动同步在开发服务器启动 90 秒后检查昨日归档，默认每轮更新最久未刷新的至多 100 个地点，轮次之间间隔 60 分钟。可在本地 .env 设置 AUTO_SYNC_MINUTES=0 关闭。启动期间保持服务进程运行。

### 游客、账户和管理员

- 首页切换城市，点击全国地图中的省份下钻，点击城市点位查看趋势。监测大屏可以全屏展示。数据分析支持 1 至 6 个城市和 4 个指标。
- 在个人中心注册普通账号。可设置默认城市、收藏、关注人群及阈值。站内消息在访问时检查，未使用短信或后台推送。退出后不显示该账户的会话。
- 普通用户能查看采集记录。管理员可发起后台采集、接入地点、停用城市和重新训练。运行 `.\.venv\Scripts\python.exe manage.py createsuperuser` 创建本地管理员，然后通过个人中心登录。项目没有内置共享密码。
- 本地问答示例为「对比北京、上海、广州最近30天的空气质量」「南京未来24小时的 AQI 走势」「影响成都空气质量的气象因素」。支持有限的追问和图表。游客会话保存在当前浏览器。

### 局域网和费用控制

在受信任的私人局域网内执行 `.\start.cmd --lan 192.168.1.20`，将示例地址换成本机实际内网 IPv4。其他设备访问该 IP 的 8001 端口。此模式限制允许的主机名，关闭调试页面和大模型；静态文件由 Django 开发服务提供。未启用 HTTPS，仅限短时课堂演示，避免使用个人常用密码或真实敏感资料。不要直接映射公网端口。

默认不调用 Qwen，也不启用付费联网搜索。在线回答需要有效的百炼 API Key，且用户明确确认免费额度保护后才能在本地设置 QWEN_FREE_CONFIRMED=1。请先查阅[百炼免费额度规则](https://help.aliyun.com/zh/model-studio/new-free-quota/)。系统不能查询账户实际余额，也不能替代平台的费用保护。启用后，问题、历史上下文和必要的城市摘要会发送给模型服务。希望严格零费用时请保持默认。若自定义环境配置，请参考 .env.example，保留现有 .env。

## 在 AI 助手查询区县天气

输入“四川宜宾明天天气是什么”，可查看 3 个区、7 个县各自的天气、最低和最高气温、日降水量及最大风速。接着问“那翠屏区呢？”会沿用明天的日期，再问“那后天呢？”会保留翠屏区。网页把模型解读与原始预报表分开显示。未配置千问或千问超时时，能联网取得天气数据就能显示明细。

- “今天”“明天”“后天”按北京时间自然日查询。“未来 24 小时”保留原有的逐小时城市查询。
- [Open-Meteo 天气接口](https://open-meteo.com/en/docs)一次接收一座城市的多个参考坐标。完整结果按城市和日期缓存 30 分钟，部分缺失时缓存 2 分钟。表格中“—”表示缺少该项数值，零降水显示为 0。
- 参考点来自 [AreaCity 2026-04-03 版](https://github.com/xiangyuecn/AreaCity-JsSpider-StatsGov/releases/tag/2025.251231.260403) 的 `ok_geo.csv`，保留地名及中心点，按地级市归组，重庆城区和郊县合并。使用 eviltransform 0.1.1 离线将 GCJ-02 坐标近似转换到 WGS84，纬度在前，经度在后。运行时直接读取 [区县坐标](datahub/data/districts_cn.json)，无需安装转换工具。参见 [AreaCity 许可](datahub/data/AreaCity-LICENSE.txt)。
- 当前目录有 333 个城市、2,813 个区县参考点。数值代表参考点附近的模型网格，无法反映区县内所有位置。三江新区、两海示范区等未单列参考点的地点暂不独立预报。未能匹配地点或日期时会提示缺少数据。

## 数据来源及局限

- [生态环境部全国空气质量状况](https://www.mee.gov.cn/hjzl/dqhj/qgkqzlzk/) 提供月度公告。页面显示实际抓取的公告标题、日期及原文链接。
- [全国空气质量历史归档](https://quotsoft.net/air/) 为第三方公开整理，存在延迟和缺测。使用其发布的 AQI，首要污染物由现有浓度辅助推断。
- [Open-Meteo](https://open-meteo.com/) 与 [CAMS](https://open-meteo.com/en/docs/air-quality-api) 提供气象及空气模型数据。估算值按 [HJ 633—2026](https://www.mee.gov.cn/ywgz/fgbz/bz/bzwb/jcffbz/202602/t20260225_1144441.shtml) 小时口径计算。模型估算、小时 AQI 均值、自动提示都不能代替官方发布或专业建议。
- 地图边界来自 [DataV.GeoAtlas](https://datav.aliyun.com/portal/school/atlas/atlas_aigc) 的高德开放平台数据，仅供课程学习交流。地图统计包括系统已接入的部分区县和乡镇。开展公开发布或商业使用前需核实相关许可。

![全国空气质量监测大屏与城市排名](docs/monitoring.png)

## 技术与提交材料

- [系统架构、ER 图、爬虫和预测流程](docs/技术与代码讲解.md)
- [测试、性能与预测评估](docs/测试与评估.md) · [338 个地点逐项数据](docs/城市评估.csv)
- [两分钟演示分镜及解说词](docs/视频分镜.md)

仓库排除了 .env、.local、虚拟环境、日志、SQLite 数据库和模型产物。已训练的本地模型应只从可信来源载入。
