"""
Mock API 层 v2 —— 本地生活场景全链路模拟
覆盖：搜索、详情、可用性检查、预订/下单、距离路线、天气、附加服务、分享
异常场景：无座、无票、时间冲突、配送不可达
"""

import random
import datetime
import math
from typing import Optional

# ============================================================
# 模拟数据库
# ============================================================

ATTRACTIONS = [
    {
        "poi_id": "attr_001", "name": "上海海昌海洋公园",
        "category": "主题乐园", "sub_type": "play", "city": "上海",
        "address": "上海市浦东新区银飞路166号",
        "lat": 31.0893, "lng": 121.9340,
        "rating": 4.6, "price": 299, "price_unit": "元/人",
        "open_time": "09:30-17:00",
        "tags": ["亲子", "海洋动物", "表演", "室内外"],
        "age_suitable": "3+",
        "highlights": ["虎鲸表演 14:00 场次最震撼", "企鹅馆可近距离互动", "海底隧道适合拍照"],
        "suitable_for": ["family", "couple", "friends"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 4.0,
        "recent_reviews": [
            "带孩子去的，虎鲸表演太震撼了，小朋友看得目不转睛",
            "企鹅馆是亮点，可以隔着玻璃近距离看，孩子超开心",
            "建议早点去，下午人会很多，热门项目要排队40分钟左右",
        ],
        "ticket_stock": 120,
    },
    {
        "poi_id": "attr_002", "name": "上海自然博物馆",
        "category": "博物馆", "sub_type": "play", "city": "上海",
        "address": "上海市静安区北京西路510号",
        "lat": 31.2322, "lng": 121.4518,
        "rating": 4.7, "price": 30, "price_unit": "元/人",
        "open_time": "09:00-17:15（周一闭馆）",
        "tags": ["亲子", "科普", "恐龙", "室内"],
        "age_suitable": "3+",
        "highlights": ["恐龙骨架展厅非常壮观", "蝴蝶房可以看到活蝴蝶", "互动体验区孩子能玩很久"],
        "suitable_for": ["family", "student"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 2.5,
        "recent_reviews": [
            "性价比超高，30块钱能逛半天，恐龙展厅孩子走不动路",
            "蝴蝶房排队比较久，建议一开馆就去",
            "二楼的互动区很棒，小朋友可以自己动手做实验",
        ],
        "ticket_stock": 200,
    },
    {
        "poi_id": "attr_003", "name": "上海迪士尼乐园",
        "category": "主题乐园", "sub_type": "play", "city": "上海",
        "address": "上海市浦东新区川沙镇黄赵路310号",
        "lat": 31.1440, "lng": 121.6570,
        "rating": 4.8, "price": 475, "price_unit": "元/人",
        "open_time": "08:30-20:30",
        "tags": ["亲子", "游乐设施", "花车巡游", "烟花"],
        "age_suitable": "4+",
        "highlights": ["创极速光轮必玩", "花车巡游下午3点", "烟花秀晚8点不要错过"],
        "suitable_for": ["family", "couple", "friends"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 8.0,
        "recent_reviews": [
            "一天根本玩不完，建议买早享卡",
            "带小朋友的话梦幻世界区域最合适",
            "夏天去真的热，一定要带防晒和水",
        ],
        "ticket_stock": 0,  # 售罄
    },
    {
        "poi_id": "attr_004", "name": "世纪公园",
        "category": "公园", "sub_type": "play", "city": "上海",
        "address": "上海市浦东新区锦绣路1001号",
        "lat": 31.2110, "lng": 121.5460,
        "rating": 4.5, "price": 0, "price_unit": "免费",
        "open_time": "06:00-18:00",
        "tags": ["亲子", "户外", "野餐", "骑行", "免费"],
        "age_suitable": "all",
        "highlights": ["大草坪适合铺垫子野餐", "有儿童游乐区", "环湖骑行约3公里"],
        "suitable_for": ["family", "friends", "couple"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 2.0,
        "recent_reviews": [
            "周末带孩子去野餐特别舒服，大草坪很干净",
            "租个四人自行车环湖骑一圈，小朋友玩得很开心",
            "免费的公园能做到这个水平真不错",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "attr_005", "name": "朱家角古镇",
        "category": "古镇", "sub_type": "play", "city": "上海",
        "address": "上海市青浦区朱家角镇",
        "lat": 31.1100, "lng": 121.0560,
        "rating": 4.4, "price": 0, "price_unit": "免费（部分景点收费）",
        "open_time": "08:30-16:30",
        "tags": ["朋友", "古镇", "拍照", "小吃", "citywalk"],
        "age_suitable": "all",
        "highlights": ["放生桥是最佳拍照点", "扎肉和粽子是必吃小吃", "课植园门票10元值得一看"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 3.0,
        "recent_reviews": [
            "比其他古镇商业化少一些，拍照出片很好看",
            "放生桥上看夕阳绝了，下午3点以后光线最好",
            "扎肉一定要吃，肥而不腻",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "attr_006", "name": "上海天文馆",
        "category": "博物馆", "sub_type": "play", "city": "上海",
        "address": "上海市浦东新区临港大道380号",
        "lat": 30.8875, "lng": 121.8891,
        "rating": 4.8, "price": 30, "price_unit": "元/人（球幕另付40元）",
        "open_time": "09:30-16:00（周一闭馆）",
        "tags": ["亲子", "科普", "天文", "室内", "球幕影院"],
        "age_suitable": "5+",
        "highlights": ["球幕影院沉浸感极强", "太阳系展厅可称体重看各星球重力", "建筑本身就是打卡点"],
        "suitable_for": ["family", "student", "friends"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 3.0,
        "recent_reviews": [
            "球幕影院一定要买，40块钱体验太值了，孩子看了两遍",
            "建筑设计很震撼，像外星基地一样，拍照超好看",
            "周末人很多，建议提前公众号预约",
        ],
        "ticket_stock": 50,
    },
    {
        "poi_id": "attr_007", "name": "teamLab无界美术馆",
        "category": "展览", "sub_type": "play", "city": "上海",
        "address": "上海市黄浦区花园港路100号",
        "lat": 31.2050, "lng": 121.4920,
        "rating": 4.7, "price": 199, "price_unit": "元/人",
        "open_time": "10:30-19:00",
        "tags": ["朋友", "展览", "拍照", "网红", "室内", "艺术"],
        "age_suitable": "6+",
        "highlights": ["光影沉浸式体验很出片", "建议穿浅色衣服拍照更好看", "周末建议预约下午场人少"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 2.0,
        "recent_reviews": [
            "光影效果太美了，随手拍都是大片",
            "穿白色裙子去的，效果绝了，朋友圈赞爆了",
            "两个小时差不多能逛完，不赶时间慢慢拍照最好",
        ],
        "ticket_stock": 80,
    },
]

RESTAURANTS = [
    {
        "poi_id": "rest_001", "name": "外婆家(世博源店)",
        "category": "杭帮菜", "sub_type": "eat", "city": "上海",
        "address": "上海市浦东新区世博大道1368号世博源L1层",
        "lat": 31.1870, "lng": 121.4890,
        "rating": 4.3, "avg_price": 75, "price_unit": "元/人",
        "open_time": "10:30-14:00, 16:30-21:00",
        "tags": ["家庭聚餐", "杭帮菜", "性价比"],
        "highlights": ["茶香鸡是招牌必点", "麻婆豆腐小朋友也能吃", "环境宽敞适合带娃"],
        "suitable_for": ["family", "friends"],
        "kid_friendly": True, "has_kids_chair": True,
        "diet_friendly": True, "diet_options": ["少油少盐可定制", "有蔬菜沙拉", "清蒸鱼低卡"],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "带小孩去的，有儿童餐椅，服务态度很好",
            "茶香鸡真的好吃，皮脆肉嫩，每次必点",
            "周末中午要等位大概30分钟，建议11点前到",
        ],
        "seats_available": 8,
        "queue_wait_minutes": 25,
    },
    {
        "poi_id": "rest_002", "name": "海底捞火锅(陆家嘴店)",
        "category": "火锅", "sub_type": "eat", "city": "上海",
        "address": "上海市浦东新区陆家嘴西路168号正大广场7F",
        "lat": 31.2400, "lng": 121.4950,
        "rating": 4.5, "avg_price": 130, "price_unit": "元/人",
        "open_time": "10:00-次日07:00",
        "tags": ["朋友聚餐", "火锅", "服务好"],
        "highlights": ["儿童乐园可托管小孩", "生日有惊喜", "番茄锅底小朋友最爱"],
        "suitable_for": ["friends", "family"],
        "kid_friendly": True, "has_kids_chair": True,
        "diet_friendly": True, "diet_options": ["番茄清汤锅底低卡", "有大量蔬菜选择", "可以少点主食"],
        "avg_dining_hours": 1.5,
        "recent_reviews": [
            "带娃去的，他们有专门的儿童乐园，大人终于能安心吃饭了",
            "服务真没话说，锅底推荐番茄+麻辣鸳鸯",
            "人均130左右，在火锅里算正常价位",
        ],
        "seats_available": 0,  # 满座
        "queue_wait_minutes": 45,
    },
    {
        "poi_id": "rest_003", "name": "南京大牌档(豫园店)",
        "category": "南京菜/小吃", "sub_type": "eat", "city": "上海",
        "address": "上海市黄浦区福佑路88号L2层",
        "lat": 31.2270, "lng": 121.4920,
        "rating": 4.4, "avg_price": 85, "price_unit": "元/人",
        "open_time": "10:30-14:30, 16:30-21:00",
        "tags": ["家庭聚餐", "南京菜", "小吃多"],
        "highlights": ["盐水鸭是招牌", "美龄粥甜甜的小孩爱喝", "民国风装修很有氛围"],
        "suitable_for": ["family", "friends"],
        "kid_friendly": True, "has_kids_chair": True,
        "diet_friendly": True, "diet_options": ["盐水鸭相对低脂", "美龄粥可选无糖", "多款清蒸菜品"],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "美龄粥必点，甜甜糯糯的，小朋友喝了一大碗",
            "盐水鸭很正宗，和南京吃到的味道差不多",
            "环境布置得像民国街道，拍照很有感觉",
        ],
        "seats_available": 15,
        "queue_wait_minutes": 10,
    },
    {
        "poi_id": "rest_004", "name": "烤匠麻辣烤鱼(南京东路店)",
        "category": "烤鱼/川菜", "sub_type": "eat", "city": "上海",
        "address": "上海市黄浦区南京东路228号",
        "lat": 31.2370, "lng": 121.4780,
        "rating": 4.3, "avg_price": 95, "price_unit": "元/人",
        "open_time": "11:00-14:00, 17:00-22:00",
        "tags": ["朋友聚餐", "烤鱼", "川菜"],
        "highlights": ["蒜香味烤鱼最受欢迎", "小龙虾季节限定必尝", "适合朋友聚会氛围好"],
        "suitable_for": ["friends"],
        "kid_friendly": False, "has_kids_chair": False,
        "diet_friendly": False, "diet_options": [],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "蒜香味烤鱼太香了，鱼肉很嫩，朋友们都说好吃",
            "四个人点一条鱼加几个小菜，人均不到100",
            "晚上去氛围更好，灯光暗暗的很适合聊天",
        ],
        "seats_available": 6,
        "queue_wait_minutes": 15,
    },
    {
        "poi_id": "rest_005", "name": "绿波廊(豫园店)",
        "category": "本帮菜/点心", "sub_type": "eat", "city": "上海",
        "address": "上海市黄浦区豫园路115号",
        "lat": 31.2268, "lng": 121.4925,
        "rating": 4.6, "avg_price": 120, "price_unit": "元/人",
        "open_time": "11:00-14:00, 17:00-20:30",
        "tags": ["本帮菜", "老字号", "点心"],
        "highlights": ["桂花拉糕是镇店之宝", "蟹粉小笼包鲜美", "百年老店历史感十足"],
        "suitable_for": ["family", "friends"],
        "kid_friendly": True, "has_kids_chair": False,
        "diet_friendly": True, "diet_options": ["清蒸系列低油", "点心可以少量多样控量"],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "桂花拉糕真绝了，软糯香甜，外面吃不到这个味道",
            "蟹粉小笼包鲜得眉毛要掉了",
            "老字号味道还是稳的，带外地朋友来很有面子",
        ],
        "seats_available": 4,
        "queue_wait_minutes": 35,
    },
    {
        "poi_id": "rest_006", "name": "wagas(新天地店)",
        "category": "轻食/西餐", "sub_type": "eat", "city": "上海",
        "address": "上海市黄浦区太仓路181弄新天地北里15号",
        "lat": 31.2220, "lng": 121.4740,
        "rating": 4.4, "avg_price": 90, "price_unit": "元/人",
        "open_time": "08:00-22:00",
        "tags": ["轻食", "健康", "减肥友好", "朋友聚餐"],
        "highlights": ["沙拉种类丰富热量标注清晰", "牛油果系列是招牌", "环境小资适合拍照聊天"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "has_kids_chair": False,
        "diet_friendly": True, "diet_options": ["全部标注卡路里", "低GI沙拉系列", "蛋白质碗适合健身人群", "可替换为全麦面包"],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "减肥期的救星，每道菜都标了卡路里，太贴心了",
            "牛油果鸡肉沙拉吃完很饱还没罪恶感",
            "环境很好，适合姐妹聚会边吃边聊",
        ],
        "seats_available": 10,
        "queue_wait_minutes": 0,
    },
    {
        "poi_id": "rest_007", "name": "炭萌虎烧烤",
        "category": "烧烤", "sub_type": "eat", "city": "上海",
        "address": "上海市徐汇区安福路附近",
        "lat": 31.2138, "lng": 121.4458,
        "rating": 4.6, "avg_price": 145, "price_unit": "元/人",
        "open_time": "11:30-14:00, 16:30-23:30",
        "tags": ["烧烤", "朋友聚餐", "安福路", "夜宵", "可代排队"],
        "aliases": ["炭萌虎", "炭萌虎烤肉", "炭萌虎烧烤店"],
        "highlights": ["炭火烤肉适合朋友局", "离武康路-安福路街区近", "晚饭时段容易排队"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "has_kids_chair": False,
        "diet_friendly": False, "diet_options": [],
        "avg_dining_hours": 1.1,
        "recent_reviews": [
            "适合三五个朋友边烤边聊，晚上人会多一些",
            "安福路逛完走过去不远，建议提前取号",
            "肉类选择够多，节奏比正餐更松一点",
        ],
        "seats_available": 2,
        "queue_wait_minutes": 28,
    },
    {
        "poi_id": "rest_008", "name": "火山石小馆",
        "category": "烧烤", "sub_type": "eat", "city": "上海",
        "address": "上海市徐汇区乌鲁木齐中路附近",
        "lat": 31.2120, "lng": 121.4430,
        "rating": 4.3, "avg_price": 118, "price_unit": "元/人",
        "open_time": "16:00-23:00",
        "tags": ["烧烤", "朋友聚餐", "少排队", "安福路"],
        "aliases": ["安福路烧烤备选", "火山石烧烤"],
        "highlights": ["离安福路步行约8分钟", "比热门店更容易入座", "适合作为少排队备选"],
        "suitable_for": ["friends"],
        "kid_friendly": False, "has_kids_chair": False,
        "diet_friendly": False, "diet_options": [],
        "avg_dining_hours": 1.0,
        "recent_reviews": [
            "不用等太久，适合临时朋友局",
            "从安福路拐过去很顺路",
        ],
        "seats_available": 8,
        "queue_wait_minutes": 5,
    },
]

# 第三类 POI：额外活动（吃完饭后）
EXTRA_ACTIVITIES = [
    {
        "poi_id": "extra_001", "name": "新天地Citywalk",
        "category": "citywalk", "sub_type": "extra", "city": "上海",
        "address": "上海市黄浦区太仓路181弄",
        "lat": 31.2210, "lng": 121.4740,
        "rating": 4.5, "price": 0, "price_unit": "免费",
        "open_time": "全天",
        "tags": ["citywalk", "拍照", "小资", "朋友", "逛街"],
        "highlights": ["石库门建筑群拍照出片", "各种特色小店可以逛", "傍晚灯光亮起来氛围绝佳"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 1.5,
        "recent_reviews": [
            "傍晚去逛特别舒服，灯亮起来很有感觉",
            "适合饭后散步消食，还能逛逛买手店",
            "拍照随便拍都好看，朋友圈素材管够",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "extra_002", "name": "滨江大道亲子骑行",
        "category": "户外活动", "sub_type": "extra", "city": "上海",
        "address": "上海市浦东新区滨江大道",
        "lat": 31.2300, "lng": 121.5000,
        "rating": 4.6, "price": 30, "price_unit": "元/小时（租车）",
        "open_time": "全天",
        "tags": ["亲子", "骑行", "户外", "江景"],
        "highlights": ["沿黄浦江骑行，江风很舒服", "有专门的儿童拖车可租", "沿途有多个冰淇淋和饮品摊"],
        "suitable_for": ["family"],
        "kid_friendly": True, "diet_friendly": True,
        "avg_visit_hours": 1.0,
        "recent_reviews": [
            "饭后骑行消食太舒服了，江风吹着特别惬意",
            "有那种后面拖个小车的亲子自行车，5岁小朋友坐里面很开心",
            "沿途风景很好，东方明珠就在对面",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "extra_003", "name": "武康路-安福路街区漫步",
        "category": "citywalk", "sub_type": "extra", "city": "上海",
        "address": "上海市徐汇区武康路",
        "lat": 31.2100, "lng": 121.4380,
        "rating": 4.7, "price": 0, "price_unit": "免费",
        "open_time": "全天",
        "tags": ["citywalk", "文艺", "咖啡", "拍照", "朋友"],
        "highlights": ["武康大楼是必打卡地标", "沿途精品咖啡馆很多", "法国梧桐树荫下走路很舒服"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 1.5,
        "recent_reviews": [
            "法国梧桐加老洋房，上海最有调性的一条路",
            "沿路买杯咖啡边走边喝，周末下午最惬意",
            "武康大楼那个路口人很多，建议工作日去拍照",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "extra_006", "name": "eau cafe 风格甜品店",
        "category": "咖啡/甜品", "sub_type": "extra", "city": "上海",
        "address": "上海市徐汇区安福路附近",
        "lat": 31.2148, "lng": 121.4470,
        "rating": 4.5, "price": 58, "price_unit": "元/人",
        "open_time": "10:00-20:30",
        "tags": ["甜品", "咖啡", "eau cafe", "安静", "设计感", "拍照", "室内"],
        "aliases": ["eau cafe", "eau", "安福路甜品", "小甜品"],
        "highlights": ["空间安静，适合短暂停留", "甜品和咖啡都适合打卡", "离炭萌虎步行约9分钟"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 0.6,
        "recent_reviews": [
            "适合逛累了坐一会儿，窗边位置更舒服",
            "甜品摆盘好看，不需要停留太久",
        ],
        "ticket_stock": 9999,
        "queue_wait_minutes": 8,
    },
    {
        "poi_id": "extra_007", "name": "MONDOLI 甜品",
        "category": "咖啡/甜品", "sub_type": "extra", "city": "上海",
        "address": "上海市徐汇区五原路附近",
        "lat": 31.2119, "lng": 121.4460,
        "rating": 4.4, "price": 52, "price_unit": "元/人",
        "open_time": "11:00-21:00",
        "tags": ["甜品", "咖啡", "少排队", "朋友", "拍照"],
        "aliases": ["mondoli", "MONDOLI", "甜品备选"],
        "highlights": ["比热门咖啡店更容易入座", "离炭萌虎步行约7分钟", "适合分享页里的备选滑卡"],
        "suitable_for": ["friends", "couple"],
        "kid_friendly": False, "diet_friendly": False,
        "avg_visit_hours": 0.5,
        "recent_reviews": [
            "不用排太久，适合临时改计划",
            "甜品不会太甜，朋友一起分着吃刚好",
        ],
        "ticket_stock": 9999,
        "queue_wait_minutes": 6,
    },
    {
        "poi_id": "extra_004", "name": "陆家嘴滨江观景+正大广场",
        "category": "综合", "sub_type": "extra", "city": "上海",
        "address": "上海市浦东新区陆家嘴西路168号",
        "lat": 31.2395, "lng": 121.4955,
        "rating": 4.4, "price": 0, "price_unit": "免费",
        "open_time": "10:00-22:00",
        "tags": ["亲子", "购物", "江景", "室内外"],
        "highlights": ["外滩对岸看天际线", "正大广场有乐高探索中心", "儿童楼层有各种亲子互动"],
        "suitable_for": ["family", "friends"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 1.5,
        "recent_reviews": [
            "饭后沿江边走走看看对岸外滩，小朋友可以去正大广场玩",
            "正大广场里面乐高探索中心很适合5-8岁小朋友",
            "夏天傍晚江边吹风太舒服了",
        ],
        "ticket_stock": 9999,
    },
    {
        "poi_id": "extra_005", "name": "豫园小吃街",
        "category": "小吃街", "sub_type": "extra", "city": "上海",
        "address": "上海市黄浦区方浜中路",
        "lat": 31.2275, "lng": 121.4920,
        "rating": 4.3, "price": 50, "price_unit": "元/人（小吃人均）",
        "open_time": "09:00-21:00",
        "tags": ["小吃", "逛吃", "朋友", "亲子"],
        "highlights": ["南翔小笼包排队也值得", "老城隍庙可以顺便逛", "各种上海传统小吃一条街"],
        "suitable_for": ["friends", "family"],
        "kid_friendly": True, "diet_friendly": False,
        "avg_visit_hours": 1.0,
        "recent_reviews": [
            "边走边吃，南翔小笼包必吃，排10分钟就行",
            "带孩子去的，各种小吃尝一点，小朋友很开心",
            "人多但是热闹，有过年逛庙会的感觉",
        ],
        "ticket_stock": 9999,
    },
]

# 附加服务
EXTRA_SERVICES = [
    {
        "service_id": "svc_001", "name": "生日蛋糕配送",
        "category": "蛋糕", "price": 168, "price_unit": "元",
        "description": "8寸鲜奶水果蛋糕，配送到指定餐厅",
        "delivery_time": "需提前2小时下单",
        "available": True,
    },
    {
        "service_id": "svc_002", "name": "鲜花花束配送",
        "category": "鲜花", "price": 128, "price_unit": "元",
        "description": "精选混搭花束，配送到指定地点",
        "delivery_time": "需提前1.5小时下单",
        "available": True,
    },
    {
        "service_id": "svc_003", "name": "气球装饰布置",
        "category": "装饰", "price": 88, "price_unit": "元",
        "description": "餐厅桌面气球装饰套装（需餐厅同意）",
        "delivery_time": "需提前3小时下单",
        "available": True,
    },
    {
        "service_id": "svc_004", "name": "代排队服务",
        "category": "跑腿", "price": 30, "price_unit": "元",
        "description": "帮你提前到餐厅排队取号",
        "delivery_time": "随时可下单",
        "available": True,
    },
]

# 用户家位置（模拟）
DEFAULT_HOME = {"lat": 31.2300, "lng": 121.4700, "address": "上海市静安区南京西路附近"}


# ============================================================
# 工具函数
# ============================================================

def search_pois(
    city: str = "上海",
    keyword: str = "",
    sub_type: str = "",
    tags: list[str] = None,
    budget_max: int = None,
    suitable_for: str = "",
    kid_friendly: bool = None,
    diet_friendly: bool = None,
) -> list[dict]:
    """搜索景点/餐厅/额外活动 POI"""
    all_pois = ATTRACTIONS + RESTAURANTS + EXTRA_ACTIVITIES
    sub_type_alias = {
        "cafe": "extra",
        "coffee": "extra",
        "dessert": "extra",
        "甜品": "extra",
        "咖啡": "extra",
        "activity": "play",
        "walk": "play",
        "citywalk": "play",
        "restaurant": "eat",
        "dining": "eat",
    }
    normalized_sub_type = sub_type_alias.get((sub_type or "").lower(), sub_type)
    results = []
    for poi in all_pois:
        if city and poi.get("city", "") != city:
            continue
        if normalized_sub_type and poi.get("sub_type", "") != normalized_sub_type:
            continue
        if keyword:
            text_pool = (poi["name"] + " ".join(poi.get("tags", [])) + " ".join(poi.get("highlights", [])) + poi.get("category", "")).lower()
            tokens = [t for t in keyword.lower().replace("/", " ").replace(",", " ").split() if t]
            if tokens and not any(t in text_pool for t in tokens):
                continue
            if not tokens and keyword.lower() not in text_pool:
                continue
        if tags:
            if not any(t in poi.get("tags", []) for t in tags):
                continue
        if suitable_for:
            if suitable_for not in poi.get("suitable_for", []):
                continue
        if kid_friendly is True and not poi.get("kid_friendly", False):
            continue
        if diet_friendly is True and not poi.get("diet_friendly", False):
            continue
        price = poi.get("price", poi.get("avg_price", 0))
        if budget_max and price > budget_max:
            continue
        results.append(poi)
    return results


def resolve_poi(name: str, city: str = "上海") -> dict:
    """解析用户明确提到的门店/地点。未命中时不编造事实。"""
    query = (name or "").lower().strip()
    if not query:
        return {"found": False, "query": name, "reason": "empty_query"}

    candidates = []
    for poi in ATTRACTIONS + RESTAURANTS + EXTRA_ACTIVITIES:
        if city and poi.get("city") != city:
            continue
        names = [poi["name"], *poi.get("aliases", [])]
        haystack = " ".join(names + poi.get("tags", []) + [poi.get("category", "")]).lower()
        if query in haystack or any(alias.lower() in query for alias in names):
            score = 1.0 if query in poi["name"].lower() else 0.82
            candidates.append((score, poi))

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        score, poi = candidates[0]
        return {
            "found": True,
            "confidence": score,
            "poi": poi,
            "poi_id": poi["poi_id"],
            "name": poi["name"],
        }

    inferred_category = "餐厅"
    if any(k in query for k in ["烧烤", "烤肉", "火锅", "餐厅"]):
        inferred_category = "餐厅"
    elif any(k in query for k in ["cafe", "咖啡", "甜品", "下午茶"]):
        inferred_category = "咖啡/甜品"
    elif any(k in query for k in ["citywalk", "漫步", "街区", "逛"]):
        inferred_category = "活动"

    return {
        "found": False,
        "query": name,
        "reason": "mock 数据中未收录该门店",
        "inferred_category": inferred_category,
        "fallback_strategy": "search_similar",
    }


def search_nearby(anchor_poi_id: str, category: str = "", radius_km: float = 2.0, tags: list[str] = None) -> list[dict]:
    """搜索锚点附近的同类/相关 POI。"""
    anchor = get_poi_detail(anchor_poi_id)
    if not anchor:
        return []

    results = []
    for poi in ATTRACTIONS + RESTAURANTS + EXTRA_ACTIVITIES:
        if poi["poi_id"] == anchor_poi_id or poi.get("city") != anchor.get("city"):
            continue
        if category:
            text = " ".join([poi.get("category", ""), poi.get("sub_type", ""), *poi.get("tags", [])]).lower()
            if category.lower() not in text:
                continue
        if tags and not any(t in poi.get("tags", []) for t in tags):
            continue
        d = get_distance(anchor_poi_id, poi["poi_id"], mode="walking")
        if d.get("distance_km", 999) <= radius_km:
            item = dict(poi)
            item["_distance"] = d
            results.append(item)

    results.sort(key=lambda x: (x["_distance"]["duration_minutes"], -x.get("rating", 0)))
    return results


def get_poi_detail(poi_id: str) -> Optional[dict]:
    """获取 POI 详情"""
    for poi in ATTRACTIONS + RESTAURANTS + EXTRA_ACTIVITIES:
        if poi["poi_id"] == poi_id:
            return poi
    return None


def check_availability(poi_id: str, date: str, num_people: int) -> dict:
    """检查可用性"""
    poi = get_poi_detail(poi_id)
    if not poi:
        return {"available": False, "reason": "POI不存在", "type": "not_found"}

    if poi.get("sub_type") in ("play", "extra"):
        stock = poi.get("ticket_stock", 9999)
        if stock <= 0:
            return {
                "available": False, "poi_id": poi_id, "type": "no_ticket",
                "reason": f"{poi['name']}门票已售罄",
                "suggestion": "建议选择其他地点或改期",
            }
        if stock < num_people:
            return {
                "available": False, "poi_id": poi_id, "type": "insufficient_ticket",
                "reason": f"{poi['name']}剩余票量不足（剩{stock}张，需{num_people}张）",
                "suggestion": "可减少人数或选择其他地点",
            }
        return {"available": True, "remaining": stock, "price_total": poi.get("price", 0) * num_people, "poi_id": poi_id}

    if poi.get("sub_type") == "eat":
        seats = poi.get("seats_available", 0)
        wait = poi.get("queue_wait_minutes", 0)
        if seats <= 0:
            return {
                "available": False, "poi_id": poi_id, "type": "no_seat",
                "reason": f"{poi['name']}当前满座",
                "queue_wait_minutes": wait,
                "suggestion": f"预计等位{wait}分钟，或选择其他餐厅",
            }
        return {"available": True, "seats_available": seats, "queue_wait_minutes": wait, "poi_id": poi_id}

    return {"available": True, "poi_id": poi_id}


def make_reservation(poi_id: str, date: str, time_slot: str, num_people: int, contact: str = "") -> dict:
    """预订/下单"""
    avail = check_availability(poi_id, date, num_people)
    if not avail.get("available"):
        return {"success": False, "error": avail.get("reason", "不可预订"), "type": avail.get("type"), "suggestion": avail.get("suggestion", "")}

    poi = get_poi_detail(poi_id)
    order_id = f"ORD{random.randint(100000, 999999)}"
    price = poi.get("price", poi.get("avg_price", 0))
    return {
        "success": True, "order_id": order_id, "poi_name": poi["name"], "poi_id": poi_id,
        "date": date, "time_slot": time_slot, "num_people": num_people,
        "total_price": price * num_people, "status": "已确认",
        "message": f"预订成功！{poi['name']}，{date} {time_slot}，{num_people}人",
    }


def order_extra_service(service_id: str, delivery_address: str, delivery_time: str, note: str = "") -> dict:
    """下单附加服务（蛋糕/鲜花等）"""
    svc = None
    for s in EXTRA_SERVICES:
        if s["service_id"] == service_id:
            svc = s
            break
    if not svc:
        return {"success": False, "error": "服务不存在"}
    if not svc["available"]:
        return {"success": False, "error": f"{svc['name']}当前不可用", "type": "service_unavailable"}

    order_id = f"SVC{random.randint(100000, 999999)}"
    return {
        "success": True, "order_id": order_id, "service_name": svc["name"],
        "price": svc["price"], "delivery_address": delivery_address,
        "delivery_time": delivery_time, "note": note,
        "message": f"{svc['name']}已下单，将于{delivery_time}前送达{delivery_address}",
    }


def list_extra_services() -> list[dict]:
    """列出可用的附加服务"""
    return EXTRA_SERVICES


def get_distance(origin_poi_id: str, dest_poi_id: str, mode: str = "driving") -> dict:
    """获取两点间距离和时间"""
    origin = get_poi_detail(origin_poi_id)
    dest = get_poi_detail(dest_poi_id)
    if not origin or not dest:
        return {"error": "POI不存在"}

    lat1, lng1 = origin["lat"], origin["lng"]
    lat2, lng2 = dest["lat"], dest["lng"]
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng/2)**2
    distance_km = round(R * 2 * math.asin(math.sqrt(a)), 1)

    speed = {"driving": 30, "transit": 20, "walking": 5, "cycling": 12}
    duration_min = max(5, round(distance_km / speed.get(mode, 30) * 60))

    return {
        "origin": origin["name"], "destination": dest["name"],
        "distance_km": distance_km, "duration_minutes": duration_min, "mode": mode,
        "description": f"从{origin['name']}到{dest['name']}，{mode}约{distance_km}公里，预计{duration_min}分钟",
    }


def get_distance_from_home(poi_id: str, mode: str = "driving") -> dict:
    """计算POI距离家的远近"""
    poi = get_poi_detail(poi_id)
    if not poi:
        return {"error": "POI不存在"}

    lat1, lng1 = DEFAULT_HOME["lat"], DEFAULT_HOME["lng"]
    lat2, lng2 = poi["lat"], poi["lng"]
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng/2)**2
    distance_km = round(R * 2 * math.asin(math.sqrt(a)), 1)

    speed = {"driving": 30, "transit": 20, "walking": 5}
    duration_min = max(5, round(distance_km / speed.get(mode, 30) * 60))

    is_nearby = distance_km <= 15

    return {
        "poi_name": poi["name"], "distance_km": distance_km,
        "duration_minutes": duration_min, "mode": mode,
        "is_nearby": is_nearby,
        "description": f"{poi['name']}距离家{'较近' if is_nearby else '较远'}，{mode}约{distance_km}公里/{duration_min}分钟",
    }


def get_weather(city: str, date: str) -> dict:
    """获取天气"""
    # Demo 场景需要稳定输出，避免演示时随机抽到雨天影响 Citywalk 主线。
    w = {"condition": "多云", "temp_high": 29, "temp_low": 22, "tip": "天气舒适，适合户外活动"}
    w.update({"city": city, "date": date})
    return w


def check_time_conflict(schedule: list[dict]) -> dict:
    """检查行程时间冲突"""
    conflicts = []
    for i in range(len(schedule) - 1):
        end_current = schedule[i].get("end_time", "")
        start_next = schedule[i+1].get("start_time", "")
        travel_min = schedule[i].get("travel_to_next_minutes", 0)

        if end_current and start_next:
            try:
                end_t = datetime.datetime.strptime(end_current, "%H:%M")
                start_t = datetime.datetime.strptime(start_next, "%H:%M")
                gap = (start_t - end_t).total_seconds() / 60
                if gap < travel_min:
                    conflicts.append({
                        "type": "time_conflict",
                        "between": [schedule[i]["name"], schedule[i+1]["name"]],
                        "issue": f"从{schedule[i]['name']}到{schedule[i+1]['name']}间隔{int(gap)}分钟，但通勤需{travel_min}分钟",
                        "suggestion": f"建议将{schedule[i+1]['name']}推迟至{(end_t + datetime.timedelta(minutes=travel_min + 10)).strftime('%H:%M')}",
                    })
            except ValueError:
                pass

    return {"has_conflict": bool(conflicts), "conflicts": conflicts} if conflicts else {"has_conflict": False, "message": "行程时间安排合理"}


def generate_share_text(plan_summary: dict) -> dict:
    """生成可分享的方案文案"""
    lines = []
    title = plan_summary.get("title", "周末出游计划")
    lines.append(f"📋 {title}")
    lines.append("")

    weather = plan_summary.get("weather_tip", "")
    if weather:
        lines.append(weather)
        lines.append("")

    for card in plan_summary.get("schedule_cards", []):
        emoji = {"play": "🎯", "eat": "🍜", "extra": "🎉"}.get(card.get("type", ""), "📍")
        lines.append(f"{emoji} {card['time']} {card['name']}")
        lines.append(f"   📍 {card.get('address', '')}")
        if card.get("price_info"):
            lines.append(f"   💰 {card['price_info']}")
        lines.append("")

    total = plan_summary.get("total_budget", 0)
    lines.append(f"💰 预计总花费：¥{total}")
    lines.append("")
    lines.append("方案确认后一键预订～你看怎么样？")

    return {"text": "\n".join(lines), "success": True}


# ============================================================
# 工具注册表
# ============================================================

TOOL_REGISTRY = {
    "resolve_poi": {
        "function": resolve_poi,
        "description": "解析用户明确提到的门店/地点；未收录时返回推断类型和降级策略，不编造事实",
        "parameters": {"name": "str - 用户提到的门店或地点名", "city": "str - 城市名"},
    },
    "search_pois": {
        "function": search_pois,
        "description": "搜索本地景点、餐厅和额外活动。支持按类型(play/eat/extra)、标签、人群、儿童友好、减肥友好等维度筛选",
        "parameters": {
            "city": "str - 城市名", "keyword": "str - 关键词", "sub_type": "str - 类型: play/eat/extra",
            "tags": "list[str] - 标签", "budget_max": "int - 预算上限/人",
            "suitable_for": "str - family/friends/couple", "kid_friendly": "bool - 儿童友好",
            "diet_friendly": "bool - 减肥/健康饮食友好",
        },
    },
    "get_poi_detail": {
        "function": get_poi_detail,
        "description": "获取POI详情",
        "parameters": {"poi_id": "str - POI标识"},
    },
    "search_nearby": {
        "function": search_nearby,
        "description": "围绕一个POI搜索附近同类或相关地点",
        "parameters": {"anchor_poi_id": "str", "category": "str", "radius_km": "float", "tags": "list[str]"},
    },
    "check_availability": {
        "function": check_availability,
        "description": "检查景点门票或餐厅座位可用性",
        "parameters": {"poi_id": "str", "date": "str - YYYY-MM-DD", "num_people": "int"},
    },
    "make_reservation": {
        "function": make_reservation,
        "description": "预订景点/餐厅，自动检查可用性",
        "parameters": {"poi_id": "str", "date": "str", "time_slot": "str", "num_people": "int", "contact": "str（可选）"},
    },
    "order_extra_service": {
        "function": order_extra_service,
        "description": "下单附加服务（蛋糕/鲜花/装饰/代排队），配送到指定地点",
        "parameters": {"service_id": "str", "delivery_address": "str", "delivery_time": "str", "note": "str"},
    },
    "list_extra_services": {
        "function": list_extra_services,
        "description": "列出所有可用的附加服务（蛋糕、鲜花、装饰、代排队等）",
        "parameters": {},
    },
    "get_distance": {
        "function": get_distance,
        "description": "计算两个POI间距离和通勤时间",
        "parameters": {"origin_poi_id": "str", "dest_poi_id": "str", "mode": "str - driving/transit/walking"},
    },
    "get_distance_from_home": {
        "function": get_distance_from_home,
        "description": "计算POI距离家的远近，判断是否'离家太远'",
        "parameters": {"poi_id": "str", "mode": "str"},
    },
    "get_weather": {
        "function": get_weather,
        "description": "获取天气预报",
        "parameters": {"city": "str", "date": "str"},
    },
    "check_time_conflict": {
        "function": check_time_conflict,
        "description": "检查行程时间冲突",
        "parameters": {"schedule": "list[dict]"},
    },
    "generate_share_text": {
        "function": generate_share_text,
        "description": "生成可分享给朋友/家人的方案文案",
        "parameters": {"plan_summary": "dict - 方案摘要"},
    },
}


def call_tool(tool_name: str, **kwargs):
    """统一工具调用入口"""
    tool = TOOL_REGISTRY.get(tool_name)
    if not tool:
        return {"error": f"工具 {tool_name} 不存在"}
    try:
        return tool["function"](**kwargs)
    except Exception as e:
        return {"error": f"工具调用失败: {str(e)}"}
