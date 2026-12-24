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

## 按来源批量导入

管理员打开成果复核 → 领域管理与成果导入，选中主领域，再选择已登记、启用且许可为 APPROVED 的来源。导入 JSON 数组，单批限同一站点 1～100 条；[三个公开样例](examples/catalog.json)须拆成三个单元素数组分别提交。来源 URL 的 HTTPS 站点必须匹配登记入口，接口不代用户访问外部网址。正式库没有核准的来源时，先由负责人核对数据许可、入口和配置版本，不能借用其他来源的许可。

| 类型 | 样例来源 | 字段映射 |
|---|---|---|
| patent | [US6285999B1](https://patents.google.com/patent/US6285999B1/en) | number 为公开号，venue 为国家或地区，year 为公开年份，署名为发明人 |
| project | [CORDIS 945539](https://cordis.europa.eu/project/id/945539) | number 为协议编号，venue 为资助项目，year 为起始年，未列明的成员留空 |
| award | [2024 年诺贝尔物理学奖](https://www.nobelprize.org/prizes/physics/2024/summary/) | venue 为颁奖机构，year 为获奖年度，署名为获奖者 |
| paper | 沿用已核准的论文元数据 | number 可填 DOI，venue 为期刊或会议 |

external_id 在单一来源内唯一。title、year、url、kind 和 venue 必填，contributors 可含公开姓名 name、机构 institution、ORCID 和公开机构域名 public_domain。禁止上传私人联系方式。相同证据再次导入返回 unchanged；同来源编号、不同内容返回 409，不覆盖历史。新建返回 published，自动追加来源返回 linked，人工候选返回 review_required。登记流程接受现成元数据，不含网站批量抓取。示例仅核对公开事实，测试库中的来源授权为隔离夹具，不能据此推断许可或正式库规模。
