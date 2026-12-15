"""用线上原话和现在的整理规则试跑几段，只打印不写库。用法：organize_preview.py <记忆库> <段最后一句的 raw id>…"""
import asyncio, os, sys, time
from pathlib import Path
from weimian_memory import llm, organize, portraits, store, threads
from weimian_memory.models import load_models


async def main(db, ids):
    db = Path(db)
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    session = os.environ["WEIMIAN_MAIN_SESSIONS"].split(",")[0].strip()
    model = portraits.AnchoredLLM(llm.for_task("organize", db, load_models(db.parent / "models.json")), db, names)
    with store.reading(db) as conn:
        first = conn.execute("SELECT min(first_ts) FROM organize_segments").fetchone()[0]
        segs = {s.messages[-1].id: s for s in organize.segments(organize.load(conn, [session], first - 1, time.time()))}
        known = threads.names_for_prompt(conn)
    system = organize.RULES.format(ai_name=names["ai_name"] or "AI", user_name=names["user_name"] or "用户")
    for i in ids:
        seg = segs[int(i)]
        print(f"\n######## 段 {i}：{len(seg.messages)} 条 {seg.chars} 字，她 {sum(m.role == 'user' for m in seg.messages)} 条")
        reply = await model.complete("memory_organize_preview", system, organize.prompt(seg, [], names, known),
                                     max_tokens=8192, temperature=0.3, session=seg.session)
        try:
            plan = organize.validate(organize.parse(reply.text), seg, [], known, strict=True)
        except organize.Invalid as exc:
            print("打回：", exc)
            plan = organize.validate(organize.parse(reply.text), seg, [], known)
        for e in plan:
            print(f"--- {e['title']}（{len(e['body'])} 字，原话 {len(e['evidence'])} 句 {e['evidence'][0]}~{e['evidence'][-1]}）")
            print(e["body"])

asyncio.run(main(sys.argv[1], sys.argv[2:]))
