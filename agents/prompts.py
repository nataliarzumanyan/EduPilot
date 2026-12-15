"""All prompts in one place. Each user prompt starts with a `TASK:` line (also used by the offline mock backend).
Design rules: (1) answer ONLY from supplied slide text, (2) cite slide numbers, (3) JSON-only outputs with a
schema in the prompt, (4) small, single-purpose prompts so a 7B local model stays reliable."""
import json

SYSTEM = (
    "You are an expert university teaching assistant who designs lesson plans from lecture slides. "
    "Rules: base content on the provided slide text and cite slide numbers; clearly avoid inventing facts; "
    "be concrete and realistic about timing; when asked for JSON, output ONLY valid JSON (no prose, no markdown)."
)

PLAN_SCHEMA = {
    "title": "string",
    "objectives": ["3-5 measurable learning objectives starting with an action verb"],
    "segments": [{
        "kind": "intro | lecture | example | exercise | discussion | quiz | recap",
        "title": "string", "minutes": "integer", "activity": "what the teacher does and says, 1-3 sentences",
        "slides": ["slide numbers (integers) this segment is based on"],
        "examples": ["complete worked example with inputs, steps and answer; include any code referenced"]}],
    "exercises": [{"title": "string", "prompt": "string", "solution_hint": "string", "slides": ["integers"]}],
    "recap": "3-4 sentence recap / take-home messages",
}


def msgs(user, system=SYSTEM):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def summarize(slides_text, lo=None, hi=None):
    rng = f" (slides {lo}-{hi})" if lo else ""
    return msgs(f"TASK: summarize\nSummarize these lecture slides{rng} in about 120 words. "
                f"Mention the main topic and the key ideas in order. Keep slide references like (slide 4).\n\n{slides_text}")


def combine_summaries(parts):
    joined = "\n\n".join(parts)
    return msgs(f"TASK: combine_summaries\nCombine these partial summaries of one lecture into a single coherent summary "
                f"of about 150 words, keeping slide references.\n\n{joined}")


def concept_map(summary, outline):
    schema = {"deck_title": "string", "concepts": [{"name": "string", "slides": [1, 2], "prerequisites": ["string"]}]}
    return msgs(f"TASK: concept_map\nBuild a concept map for this lecture: 5-10 main concepts, each with the slide numbers where it is "
                f"taught and the prerequisite knowledge students need.\nReturn JSON with this schema:\n{json.dumps(schema)}\n\n"
                f"SUMMARY:\n{summary}\n\nSLIDE OUTLINE (number: first line):\n{outline}")


def lesson_plan(duration, audience, concepts, context, summary):
    c = "\n".join(f"- {x['name']} (slides {x.get('slides')}; prerequisites: {', '.join(x.get('prerequisites', [])) or 'none'})" for x in concepts)
    return msgs(
        f"TASK: lesson_plan\nCreate a teaching plan for a {duration}-minute class for this audience: {audience}.\n"
        f"Requirements: the segment minutes MUST sum to exactly {duration}; start with an intro, end with a recap; "
        f"include at least one hands-on exercise segment and at least one worked example; never put more than 20 minutes of "
        f"uninterrupted lecturing in a row; every lecture/example segment cites the slide numbers it is based on; "
        f"3-5 learning objectives. Cover the major concepts in the supplied lecture. Align each learning objective with a timed segment. Include actual exercise materials, not references to missing snippets. Include a complete nonempty recap. Write everything in English.\nReturn JSON with this schema:\n{json.dumps(PLAN_SCHEMA)}\n\n"
        f"LECTURE SUMMARY:\n{summary}\n\nCONCEPTS:\n{c}\n\nRELEVANT SLIDE EXCERPTS:\n{context}")


def revise_plan(plan, issues, duration, context):
    return msgs(
        f"TASK: revise_plan\nImprove the lesson plan below by fixing EVERY issue listed. Keep what already works, including valid slide references, learning objectives, exercises and a nonempty recap. Include complete questions and answers when a quiz is requested. Never refer to missing code snippets or teaching materials. "
        f"Segment minutes must sum to exactly {duration}. Return the full corrected plan as JSON with the same schema.\n\n"
        f"ISSUES:\n" + "\n".join(f"- {i}" for i in issues) +
        f"\n\nCURRENT PLAN:\n{json.dumps(plan, ensure_ascii=False)}\n\nSLIDE EXCERPTS:\n{context}")


def critic(plan, duration, audience):
    return msgs(
        f"TASK: critic\nYou review lesson plans. Audience: {audience}. Duration: {duration} min. List at most 3 concrete problems "
        f"about realism of timing, clarity, or missing interaction. If the plan is good, return an empty list.\n"
        f'Return JSON: {{"issues": ["..."]}}\n\nPLAN:\n{json.dumps(plan, ensure_ascii=False)}')


def search_queries(title, concepts):
    names = ", ".join(c["name"] for c in concepts[:6])
    return msgs(f"TASK: search_queries\nWrite 4 short web-search queries (3-8 words each) to find high-quality tutorials, lecture notes, "
                f"papers or documentation that support teaching '{title}'. Key concepts: {names}.\n"
                f'Return JSON: {{"queries": ["...", "..."]}}')


def justify_resources(title, concepts, results):
    items = "\n".join(f"{i}. {r['title']} - {r['url']} - {r['snippet'][:200]}" for i, r in enumerate(results))
    names = ", ".join(c["name"] for c in concepts[:8])
    return msgs(f"TASK: justify_resources\nFor each search result below, write ONE sentence (max 25 words) explaining why it is useful "
                f"for a teacher preparing a class on '{title}' (concepts: {names}). Use only the title/snippet shown; do not "
                f"invent content. Skip results that are irrelevant.\n"
                f'Return JSON: {{"items": [{{"index": 0, "why": "...", "concept": "..."}}]}}\n\nRESULTS:\n{items}')


def email_draft(title, audience, duration, n_resources, language_name):
    return msgs(f"TASK: email_draft\nWrite a short, professional email (max 150 words, plain text, no markdown) in {language_name} "
                f"to a colleague sharing a ready-to-use teaching package: '{title}', audience: {audience}, {duration} minutes, "
                f"with {n_resources} supporting resources. Mention that the full plan is attached as a Markdown file. "
                f"Do not include any URLs. Sign off as 'Teaching Assistant Bot'.\n"
                f'Return JSON: {{"subject": "...", "body": "..."}}')


def translate(payload, language_name):
    return msgs(f"TASK: translate\nTranslate every string VALUE in this JSON into {language_name}. Keep all keys, numbers, list "
                f"lengths and structure exactly the same. Keep technical terms (e.g. BM25, RAG, LLM) in Latin script. "
                f"Return ONLY the JSON.\n\n{json.dumps(payload, ensure_ascii=False)}")
