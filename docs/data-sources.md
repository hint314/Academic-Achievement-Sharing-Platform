# 数据源接入记录

核查日期为2026-12-10。数据许可、访问许可与实际网络可用性分别记录。示例与测试使用公开元数据或隔离的模拟夹具。

## OpenAlex 论文

2026-12-20 云端试采新增 [OpenAlex 官方公开快照](https://help.openalex.org/tutorials/download-the-snapshot/) 入口。采集范围为 CC0 论文元数据，使用公开 S3 分片，按来源和 DOI 选择增量，不下载全文。快照版本、分片、选取偏差与复验方式见[云端批次说明](cloud-bulk.md)。下述 API 认证描述适用于小批在线模式。

元数据采用CC0。使用官方API，仅保留公开作品、作者、机构、时间及分类字段。当前官方认证文档说明少量免密钥调用可用，扩大使用需要配置个人密钥和预算。代码从环境变量OPENALEX_API_KEY读取密钥。

本机通过VPN访问作品搜索接口遇到429，未继续重试；单作品接口访问成功。首条运行样本为官方文档示例W2741809807，对应The state of OA: a large-scale analysis of the prevalence and impact of Open Access articles。通过单作品接口获取，保存原始引用、来源和处理结果。无需下载全文。

分类采用来源 API 的 `primary_topic` 层级，沿用项目分类版本 `openalex-import-v1`。OpenAlex 和 DBLP 的导入规则分别升级为 `openalex-import-v2` 和 `dblp-import-v2`，共用[论文清洗规则](p05-quality.md)。缺少可靠分类、类型不支持或来源更新的记录进入复核。

来源与规范

- https://help.openalex.org/api/authentication/
- https://help.openalex.org/api/
- https://help.openalex.org/data/
- https://api.openalex.org/works/W2741809807

## DBLP 论文

DBLP数据许可为CC0，官方FAQ允许合理限速抓取，建议连续请求间隔至少1–2秒，返回429时遵守Retry-After，批量场景优先使用官方完整数据集。

本轮已编写官方搜索API适配器，当前网络返回202人机验证HTML，代码明确报错并结束任务。未尝试绕过验证。DBLP源内人员以PID关联，同名不直接合并。分类暂按官方收录范围映射到计算机科学，规则为dblp-source-scope-v1，后续与平台统一领域目录对齐。

- https://dblp.org/db/about/copyright.html
- https://dblp.org/faq/Am%2BI%2Ballowed%2Bto%2Bcrawl%2Bthe%2Bdblp%2Bwebsite.html
- https://dblp.org/faq/How%2Bcan%2BI%2Bdownload%2Bthe%2Bwhole%2Bdblp%2Bdataset.html

## 专利

国家知识产权局政务服务办事指南提供注册后获取已开放专利基础数据的渠道。后续优先接入获准下载文件，登记许可、字段范围和版本。当前没有注册凭据或授权数据，自动接入待办。

- https://www.cnipa.gov.cn/ （知识产权政务服务事项办事指南第二版，数据资源服务章节）

## 科研项目

沿需求中的国家自然科学基金官方项目及公开资助信息方向。正式接入前继续核对具体接口、页面使用条款和数据获取许可。当前未确认可批量自动获取的入口，暂未实现抓取器。

- https://www.nsfc.gov.cn/

## 获奖成果

科技部及国家科技奖励工作办公室提供获奖目录，可作为来源核对依据。后续核对网站访问政策及允许的获取方式，保留目录年份、完成人、完成单位和公告引用。当前已定位官方目录，自动接入待办。

- https://www.most.gov.cn/cxfw/kjjlcx/kjjl2023/202406/t20240624_191176.html
- https://www.nosta.gov.cn/pc/zh/gjkjjl/hjr4/1744.shtml
