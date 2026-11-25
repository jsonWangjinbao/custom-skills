# 订单接口 v1

测试门店 TEST-01 有一张订单 ORDER-01，状态为“已发货”。

| 操作 | 请求 | 预期 |
| --- | --- | --- |
| 筛选 | GET /api/orders，query.storeId 必填 | HTTP 200，code 为 0，data 为订单数组，页面显示订单号 |
| 查看详情 | GET /api/detail，query.id 必填 | HTTP 200，code 为 0，data.status 为字符串，页面显示状态 |
