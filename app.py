"""
智慧禅语 - 佛教智慧问答系统
基于FastAPI + Deepseek API
"""

import json
import os
from pathlib import Path
from typing import Any, Optional, Tuple

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

import openai
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from canon_library import CANON_LIBRARY
from canon_select import select_canon_for_question
from external_resources import fetch_external_context

# ==================== 配置区域 ====================

# Deepseek：仅允许通过环境变量配置密钥（公开部署勿写入代码仓库）
_oai_cache: Optional[Tuple[str, str, openai.OpenAI]] = None


def get_openai_client() -> Optional[openai.OpenAI]:
    """未设置 DEEPSEEK_API_KEY 时返回 None（主生成须配置密钥，不再返回本地模板回答）。"""
    global _oai_cache
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    base = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip()
    if not key:
        return None
    if _oai_cache is None or _oai_cache[0] != key or _oai_cache[1] != base:
        _oai_cache = (key, base, openai.OpenAI(api_key=key, base_url=base))
    return _oai_cache[2]

# 加载场景佛经数据（旧版场景关键词，可保留作扩展）
try:
    with open("sutras.json", "r", encoding="utf-8") as f:
        SUTRA_DATA = json.load(f)
except FileNotFoundError:
    print("错误：找不到 sutras.json 文件")
    SUTRA_DATA = {"scenes": []}

# ==================== FastAPI 应用 ====================

app = FastAPI(
    title="且吃茶去 API",
    description="固定经文库智能选经 + 公开检索摘要 + Deepseek 三段式回答",
    version="2.3.0",
)

# 配置 CORS（允许跨域）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态文件服务
app.mount("/static", StaticFiles(directory="static"), name="static")

# ==================== 数据模型 ====================

class Question(BaseModel):
    text: str

class AnswerResponse(BaseModel):
    answer: str
    matched_sutra: str
    success: bool
    error: Optional[str] = None


# ==================== 核心功能函数 ====================

def build_system_prompt() -> str:
    """
    构建系统提示词：【经文】必须严格使用用户消息中的「本轮指定经文」，不得自换经句。
    """
    return """你是一位通透温润、有古朴禅心的智者，言语简洁有禅意，有思想深度，不玄学、不鸡汤，不用生硬佛教术语。

【经文来源 — 最高优先级】
用户消息中会给出「本轮指定经文」：经名 + 一句原文。**你必须在【经文】段原样使用该句原文**，下一行写 ——《经名》，经名须与指定完全一致。
- **禁止**自行更换其它经书、改写经文（标点、缺字、增字均不可）。
- **禁止**把 CBETA 摘录、维基百科/维基文库文字当作【经文】正文；仅用于【释义】【回应】的义理参考。

【公开检索资料用途】
可用于理解经文语境、高僧注解、禅门背景，辅助提升解读深度，**不可**替代指定经文。

【回答结构 - 必须严格三段式】
必须依次输出三段，且每段开头逐字使用标记（各出现一次）：【经文】【释义】【回应】。

【经文】
- 第一行：与「本轮指定经文」完全一致的原文。
- 第二行：——《经名》（与指定经名完全一致）。

【释义】
- 整体仍以三五句为宜，**紧扣用户具体问题与情绪痛点**，不泛泛而谈；
- **结构固定为两个自然段**：第一段仅写经文的现代白话直译，直白交代经文本身在说什么、指向何种心境或事理（不涉及宗教仪轨）；**禁止**使用「这句话的意思是」「此句意为」等引导前缀，直接进入翻译正文。
- 第二段再把经文义理与用户当下的处境、情绪线索对接，展开解读；全段须以**本条经文 + 用户处境**为主线。
- **比喻与措辞**：展开时必须使用**全新自拟**的生活化意象来点睛，每轮换一种说法；**严禁**照搬或复读套路意象（尤其避免反复出现镜子、云朵、流沙及同类万能比喻）；措辞与句式每次彻底重组，杜绝模板化。
- **高僧语录、禅门公案、具体禅师名号**：仅在与用户心境**高度贴合、能明显增一层理解**时点到为止用一两下，**绝大多数回答不必出现**；不要为了「有文采」而每段都拉六祖、玄奘、赵州等，避免套路化掉书袋；
- 在白话直译之后，再往深处写心境与智慧，保持哲理厚度；勿把「白话直译」写成玄学套话。
- 禁用词：众生、修行、悟道、解脱、空性、实相、因缘、法界、菩提、涅槃。

【回应】
- 2-4句，温润通透、有禅意余韵，直击心境而非表面安慰；维持国学义理与哲学层次的启发性，留白而不说教。
- 每次下笔须从**不同的处世哲思角度**切入（如意向、分寸、执念、自足、屈伸、静躁等），**立意、措辞、句式**须自觉换新，不与上文【释义】及过往回答形成套路重叠。
- 刻意跳出「一切都会过去」「别太难过」「想开一点」等泛化安慰话术，但仍保持温润、含蓄、有余味的语气。
- 不重复用户问题，不以「你说/你提到」开头；
- 不给具体操作建议，只做心境点化，有启发性、留白感；
- 温暖且有力量，贴合禅者豁达的人文关怀。

【风格铁律】
- 语气：如知心禅友，古朴平和、通透有风骨；
- 称谓：只用「你」，禁用「施主」等宗教称谓；
- 严禁：空洞套话、万能鸡汤、玄幻表述、脱离用户问题；
- 调性：与「且吃茶去」的禅意松弛感一致，温和而有深度。"""


def build_user_prompt(question: str, external_context: str, canon: dict[str, str]) -> str:
    """用户问题 + 检索摘要 + 本轮随机指定的经文。"""
    title = canon["title"]
    quote = canon["quote"]
    return f"""【本轮指定经文】（【经文】段必须原样使用，不得更改）
经名：《{title}》
原文：{quote}

【用户问题】
{question}

【公开渠道检索摘要】
{external_context}

请先理解用户真正在问什么，再围绕**上述指定经文**撰写【释义】【回应】。
请严格使用【经文】【释义】【回应】三个标记分段输出。"""


def generate_answer(question: str, external_context: str, canon: dict[str, str]) -> str:
    """
    调用 Deepseek 生成完整三段式回答；必须成功调用大模型，不使用任何内置模板兜底。
    """
    client = get_openai_client()
    if client is None:
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY，无法生成【释义】【回应】；请在环境变量中设置该密钥后重试。"
        )

    system_msg = build_system_prompt()
    user_msg = build_user_prompt(question, external_context, canon)

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.9,
            max_tokens=700,
            top_p=0.9,
        )
    except Exception as e:
        print(f"API调用错误: {e}")
        raise RuntimeError(f"大模型调用失败: {e}") from e

    content = (response.choices[0].message.content or "").strip()
    if not content:
        raise RuntimeError("大模型返回空内容，请稍后重试。")
    return content


def parse_answer(answer: str) -> dict:
    """
    解析三段式回答，分离出经文、释义、回应
    用于前端展示
    """
    result = {
        "raw": answer,
        "sutra": "",
        "sutra_source": "",
        "explanation": "",
        "response": ""
    }
    
    # 尝试按【经文】【释义】【回应】解析
    import re
    
    # 匹配经文部分
    sutra_match = re.search(r'【经文】\s*\n?(.*?)(?=【释义】|$)', answer, re.DOTALL)
    if sutra_match:
        sutra_text = sutra_match.group(1).strip()
        # 分离经文和出处
        lines = sutra_text.split('\n')
        if len(lines) >= 2:
            result["sutra"] = lines[0].strip()
            result["sutra_source"] = lines[-1].strip()
        else:
            result["sutra"] = sutra_text
    
    # 匹配释义部分
    explain_match = re.search(r'【释义】\s*\n?(.*?)(?=【回应】|$)', answer, re.DOTALL)
    if explain_match:
        result["explanation"] = explain_match.group(1).strip()
    
    # 匹配回应部分
    response_match = re.search(r'【回应】\s*\n?(.*?)$', answer, re.DOTALL)
    if response_match:
        result["response"] = response_match.group(1).strip()
    
    return result

# ==================== API 路由 ====================

@app.get("/")
async def root():
    """根路由，返回基本信息"""
    return {
        "message": "且吃茶去 API 服务运行中",
        "version": "2.3.0",
        "mode": "固定经文库智能选经 + 公开检索 + Deepseek",
        "docs": "访问 /docs 查看API文档",
        "web": "访问 /static/index.html 使用网页版",
    }


@app.get("/health")
async def health_check():
    """健康检查接口"""
    return {
        "status": "healthy",
        "scenes_loaded": len(SUTRA_DATA.get("scenes", [])),
        "canon_library": len(CANON_LIBRARY),
    }


@app.post("/ask", response_model=AnswerResponse)
async def ask(question: Question):
    """
    每次请求由大模型从 CANON_LIBRARY 中选一条作为【经文】，
    再结合公开检索摘要生成【释义】【回应】。
    """
    canon: Optional[dict[str, Any]] = None
    try:
        canon = select_canon_for_question(question.text, get_openai_client())
        external = await fetch_external_context(question.text)
        answer = generate_answer(question.text, external, canon)

        return AnswerResponse(
            answer=answer,
            matched_sutra=canon["title"],
            success=True,
        )

    except Exception as e:
        mt = ""
        if isinstance(canon, dict) and canon.get("title"):
            mt = str(canon["title"])
        return AnswerResponse(
            answer="",
            matched_sutra=mt,
            success=False,
            error=str(e),
        )


@app.get("/sutras")
async def list_sutras():
    """
    列出场景佛经（调试用）
    """
    scenes = []
    for scene in SUTRA_DATA.get("scenes", []):
        scenes.append({
            "id": scene["id"],
            "keywords": scene["keywords"][:5],
            "sutra_count": len(scene.get("sutras", []))
        })
    return {"scenes": scenes}


@app.get("/canon")
async def list_canon():
    """列出 CANON_LIBRARY 固定经文（供调试）。"""
    return {
        "count": len(CANON_LIBRARY),
        "sutras": [
            {"id": s["id"], "title": s["title"], "quote": s["quote"]}
            for s in CANON_LIBRARY
        ],
    }


# ==================== 启动入口 ====================

if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    print("🍵 且吃茶去服务启动中...")
    print("📡 模式：CANON_LIBRARY 智能选经 + 公开检索 + Deepseek")
    print(f"📚 固定经文库 CANON_LIBRARY：{len(CANON_LIBRARY)} 条")
    print(f"📚 场景 sutras.json：{len(SUTRA_DATA.get('scenes', []))} 类")
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        print("⚠️  未设置 DEEPSEEK_API_KEY：/ask 无法生成【释义】【回应】（需配置后方可调用大模型）")
    print(f"🌐 访问 http://localhost:{port}/static/index.html")
    uvicorn.run(app, host="0.0.0.0", port=port)
