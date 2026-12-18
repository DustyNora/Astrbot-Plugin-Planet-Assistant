"""Reply format hierarchy shared by dispatch and the settings view."""

MODES = ("text", "image", "markdown", "hybrid")

# (ID, label, commands with aliases). First name in each tuple is canonical.
REPLY_GROUPS = (
    (
        "catalog",
        "图鉴与生活",
        (
            ("图鉴", "物品", "items"),
            ("图鉴搜索", "搜索"),
            ("菜谱", "食谱", "recipes"),
            ("食材", "食材分类"),
            ("AI搜", "ai搜", "ai问", "ai搜索", "ai问答"),
            ("友邻", "好友", "neighbors"),
            ("花卉", "花", "杂交", "花卉杂交"),
        ),
    ),
    (
        "exploration",
        "星屿与探索",
        (
            ("星屿", "岛屿", "islands"),
            ("星海",),
            ("生物", "creatures"),
            ("鱼类", "鱼"),
        ),
    ),
    (
        "market",
        "作物与菜市",
        (
            ("作物", "crops"),
            ("菜价", "今日菜价"),
            ("排行", "巨物榜"),
            ("格连商店", "格连"),
            ("寄售",),
            ("求购",),
            ("官方菜价",),
            ("官方商店",),
            ("菜市看板",),
        ),
    ),
    (
        "community",
        "星谷社区",
        (
            ("组队", "联机组队"),
            ("邀请码",),
            ("星球分享", "星球"),
            ("米游社",),
        ),
    ),
    ("guides", "攻略", (("攻略", "指南"),)),
    (
        "reference",
        "活动与资料",
        (
            ("游戏资料",),
            ("在线资料", "实时资料"),
            ("站点资料",),
            ("资料来源",),
            ("兑换码", "cdk"),
        ),
    ),
    (
        "navigation",
        "清单与帮助",
        (("列表", "清单"), ("帮助", "help", "菜单", "")),
    ),
)
GROUP_IDS = {group for group, _, _ in REPLY_GROUPS}
COMMANDS = {
    alias.casefold(): (group, names[0])
    for group, _, commands in REPLY_GROUPS
    for names in commands
    for alias in names
}
COMMAND_IDS = {canonical for _, canonical in COMMANDS.values()}


def clean_overrides(value, keys, *, strict=False):
    """Store only explicit choices; absent keys inherit the parent mode."""
    if not isinstance(value, dict):
        if strict:
            raise ValueError("回复覆盖设置格式无效")
        return {}
    result = {}
    for key, mode in value.items():
        if key not in keys or mode not in MODES:
            if strict:
                raise ValueError("存在无效的回复分类、指令或方式")
            continue
        result[key] = mode
    return result


def resolve_mode(action, default, groups, commands):
    group, command = COMMANDS.get(action.casefold(), (None, None))
    return commands.get(command, groups.get(group, default))


def reply_options():
    return [
        {
            "id": group,
            "label": label,
            "commands": [names[0] for names in commands],
        }
        for group, label, commands in REPLY_GROUPS
    ]
