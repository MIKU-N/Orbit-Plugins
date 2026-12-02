# Orbit Plugins · 社区插件市场仓库

[Orbit](https://github.com/MIKU-N/Orbit) 官方社区扩展插件市场源仓库。

在 Orbit **设置 → 组件中心 → 插件市场** 中默认已内置本源，可一键浏览、校验并安装社区插件；也支持任意第三方 Fork 本仓库结构作为自定义插件源。

---

## 仓库结构

```text
Orbit-Plugins/
├── registry.json                      # GitHub Actions 自动生成的市场索引（请勿手动编辑）
├── dist/                              # 自动打包的插件 .zip 产物（请勿手动编辑）
├── plugins/
│   └── community.zhihuifangdong/      # 每个插件独立目录，目录名必须等于 manifest.id
│       ├── manifest.json              # 插件清单（必需）
│       ├── widget.html                # 或 widget.mjs（入口文件，必需）
│       └── README.md                  # 插件说明（推荐）
├── scripts/
│   └── build_registry.py              # 校验清单、确定性打包与索引生成脚本
└── .github/workflows/
    └── build-registry.yml             # PR 自动校验 + 合并 main 自动更新 registry.json 与 dist/
```

---

## 如何提交新插件

1. 在 `plugins/` 下新建目录，目录名必须与 `manifest.json` 中的 `id` 完全一致（小写 `<namespace>.<name>` 格式，禁止使用 `orbit.` 前缀）。
2. 在目录中放入 `manifest.json`、入口文件（`widget.html` 或 `widget.mjs`）及 `README.md`。
   - 推荐在 `manifest.json` 顶层补充市场展示字段：
     - `author`: 作者名
     - `category`: 分类（`life` / `tools` / `monitor` / `media` / `productivity` / `other`）
     - `tags`: 标签数组（如 `["水电", "生活"]`）
     - `minOrbitVersion`: 最低兼容的 Orbit 版本（如 `"0.2.3"`）
   - 也可在本地运行 `python3 scripts/build_registry.py --check` 预检。
3. 提交 Pull Request 到 `main` 分支：
   - **PR 阶段**：GitHub Actions 自动校验 `manifest.json` 格式、入口文件、包体大小与权限声明。
   - **合并到 `main` 后**：GitHub Actions 自动确定性打包 `dist/<id>-<version>.zip`、计算 SHA-256 哈希，并自动提交更新 `registry.json`。

---

## 已收录插件

| 插件 | ID | 版本 | 说明 |
| :--- | :--- | :--- | :--- |
| **数字时钟** | `community.clock` | `1.0.0` | 居中极简数字时钟与中文日期显示，默认无卡片悬浮，支持点击切换秒数与 12/24 小时制 |
| **每日一言** | `community.hitokoto` | `1.0.0` | 在线一言 API、自定义文案接口与 24 条精选内置语录库，支持自动轮播与点击切换 |
| **实时天气** | `community.weather` | `1.0.0` | 免 Token 中国气象局（CMA）与 Open-Meteo 全球天气，可选彩云天气，支持经典与文案时钟双样式 |
| **施王智慧房东** | `community.zhihuifangdong` | `1.0.0` | 查询剩余电量、冷水/热水余量及实时电表遥测，支持手机号+密码服务端加密登录与自动续期 |
