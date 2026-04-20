# 🪷 智慧禅语

一个基于佛教智慧的问答系统，用温暖、诗意的方式回应现代人的困惑。

## 核心特点

- **三段式回答**：【经文】→【释义】→【回应】
- **诗意而不玄幻**：用生活化比喻，不用佛教大词
- **温暖治愈**：鼓励、安慰、引发思考
- **场景匹配**：自动根据问题匹配最相关的佛经

## 快速启动

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 运行服务

```bash
python app.py
```

或使用 uvicorn：

```bash
uvicorn app:app --reload
```

### 3. 访问

打开浏览器访问：`http://localhost:8000/static/index.html`

### 4. 微信小程序（独立项目）

小程序工程与网页版**并列**，见上级目录 **`buddha-wisdom-wxapp/`**（全屏 web-view 嵌 H5）。  
本目录下的 `miniprogram/README.md` 仅作跳转说明。

## 发布到公网（GitHub + Render）

本站后端是 **Python（FastAPI）**，[GitHub Pages](https://pages.github.com/) 只能托管静态页，**不能直接跑本仓库的后端**。常见做法是：**代码放在 GitHub**，用 **[Render](https://render.com/)**（免费档）连仓库自动部署，把公网地址发给朋友即可。

### 1. 推到 GitHub

1. 在 GitHub 新建一个仓库（例如 `buddha-wisdom`），**不要**勾选自动添加 README（避免推送冲突）。
2. 在本目录执行（把 `你的用户名` 和仓库名改成你的）：

```bash
cd buddha-wisdom
git remote add origin https://github.com/你的用户名/你的仓库名.git
git push -u origin main
```

若还没有 `main` 分支或首次提交，可先：`git add -A && git commit -m "Initial commit"` 再 `git push`。

### 2. 在 Render 上部署

1. 用 GitHub 账号登录 [Render](https://render.com/)，授权访问你的仓库。
2. **New → Blueprint**，选中包含本项目的 GitHub 仓库；若识别到根目录的 `render.yaml`，按提示创建 Web Service。
3. 创建过程中会为 `DEEPSEEK_API_KEY` 留空，请在服务的 **Environment** 里填入你的 [Deepseek](https://platform.deepseek.com/) API Key 并保存；**不要**把密钥写进代码或提交到 GitHub。
4. 部署成功后，打开 Render 给出的地址，访问：

`https://你的服务名.onrender.com/static/index.html`

免费实例冷启动可能需等待十几秒，首次打开请稍候。

### 3. 仅密钥说明

本地开发可复制 `.env.example` 为 `.env` 并填写 `DEEPSEEK_API_KEY`（`.env` 已被 `.gitignore` 忽略）。未配置密钥时，接口会返回**本地备用回答**，便于预览，但无 AI 润色。

## 项目结构

```
（工作区示例）
buddha-wisdom/           # 网页版 + FastAPI 后端
├── app.py
├── canon_library.py     # 固定经文列表 CANON_LIBRARY（可编辑）
├── canon_select.py      # 大模型智能选经
├── canon_sutras.json    # 历史参考数据（运行时不用于选经）
├── sutras.json
├── requirements.txt
├── README.md
├── miniprogram/         # 仅 README：指向 wxapp 工程
└── static/
    └── index.html

buddha-wisdom-wxapp/     # 微信小程序（单独用开发者工具打开）
├── app.js
├── pages/webview/
└── README.md
```

## API接口

### POST /ask
提问接口

**请求体：**
```json
{
  "text": "最近工作压力很大，感觉很疲惫"
}
```

**响应：**
```json
{
  "answer": "【经文】\n少欲知足，身心自在。\n——《八大人觉经》...",
  "matched_sutra": "八大人觉经",
  "success": true
}
```

### GET /health
健康检查

### GET /sutras
列出所有场景（调试用）

## 场景分类

目前支持13种人生困境场景：

1. **工作压力** - 加班、疲惫、想辞职
2. **感情失意** - 分手、失恋、放不下
3. **未来焦虑** - 迷茫、担心、怕失败
4. **愤怒冲突** - 生气、吵架、委屈
5. **自我怀疑** - 自卑、不够好、失败感
6. **死亡离别** - 亲人去世、恐惧死亡
7. **攀比嫉妒** - 羡慕、不公平、别人比我好
8. **金钱焦虑** - 穷、没钱、经济压力
9. **孤独寂寞** - 一个人、空虚、没人懂
10. **后悔遗憾** - 当初、如果、做错选择
11. **健康生病** - 身体不舒服、担心健康
12. **失眠困扰** - 睡不着、熬夜、多梦
13. **亲子关系** - 教育孩子、父母不理解

## 技术架构

- **后端**：FastAPI + Python 3.8+
- **前端**：HTML5 + CSS3 + Vanilla JS
- **AI接口**：Deepseek API
- **选经**：`CANON_LIBRARY` 固定列表 + 大模型按问题选 1 条；`sutras.json` 仅场景调试（`/sutras`）

## 配置说明

- 通过环境变量 **`DEEPSEEK_API_KEY`** 配置 Deepseek 密钥（参见仓库根目录 **`.env.example`**）。
- 可选：**`DEEPSEEK_BASE_URL`**，默认 `https://api.deepseek.com/v1`。

## 使用提示

1. 尽量具体描述你的困扰，这样匹配更准确
2. 可以用自然语言，不用拘泥于特定词汇
3. 每次回答会从固定经文库中智能选取最贴切的一条作为【经文】
4. 如果API调用失败，会返回本地备用回答

## 后续优化方向

- [ ] 增加更多场景分类
- [ ] 实现用户历史记录
- [ ] 添加收藏功能
- [ ] 每日一句推送
- [ ] 微信小程序版本
- [ ] 迁移到语义检索（RAG）

## 注意事项

⚠️ Deepseek API 有调用限制，请合理使用。

## 许可

个人学习使用，请勿用于商业用途。