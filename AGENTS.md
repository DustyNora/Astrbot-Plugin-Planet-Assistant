# AstrBot 插件开发约定

- 仓库根目录即 AstrBot 插件目录；保留 `main.py`、`metadata.yaml`、随包的 `resources/`、上游许可证和 `astrbot_plugin_planet_assistant.zip` 发布包。
- 使用相对导入，确保仓库可以在 AstrBot 中按插件目录加载。查询本地资料不依赖网络；星光小站只读取公开数据。官方市集由管理员在已启用的群聊或私聊查询，使用独立客户端，会话凭据仅发往官方市集接口。
- 修改后运行 `python -m pytest -q`、`ruff check .` 和 `ruff format --check .`。测试使用 AstrBot API 替身，不调用社区接口。
- 不要提交本地工作区设置、缓存、安装包或凭据。真实宿主加载验证未完成前不要将其描述为已验证。