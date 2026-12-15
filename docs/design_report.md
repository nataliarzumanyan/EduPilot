# Design Report: Agentic Telegram Teaching Assistant
**Course:** AUA NLP | **Author:** [YOUR NAME] | **Repo:** [GITHUB URL]
> Everything in [BRACKETS] must be replaced with YOUR measured numbers/decisions before submission. Keep the final PDF to 2-4 pages.

## 1. Problem and design goals
The system turns lecture slides into a teaching package (objectives, timed plan, exercises, links, email) through a Telegram bot, using only a
local LLM. Goals: (1) reliability and clear behaviour over model size, (2) every claim traceable to a slide or a web result, (3) no email without
explicit user approval, (4) swappable LLM backend.

## 2. Architecture
Telegram long polling -> per-chat session state machine (IDLE -> READY -> COLLECTING -> WORKING -> PREVIEW -> SENT) -> orchestrator -> four tools
(slide parser/retriever, web search, email, logger). I implemented the Telegram client directly on the Bot API with `requests` instead of a framework,
which keeps dependencies small and lets the whole conversation flow be unit-tested with a fake API object. A custom finite-state pipeline was chosen over
LangGraph/ReAct because the workflow is fixed and linear with one repair loop; a fixed pipeline is easier to debug and much more predictable with a 7B model
than free-form tool selection. [Optionally add 2 sentences on why you did / did not use a ReAct loop, referencing the ArmLLM Agents materials.]

(Insert the architecture diagram from README or draw your own.)

## 3. Local LLM backend and model choice
- Server: [vLLM X.Y / llama.cpp build N] exposing `/v1/chat/completions`; the app calls only `generate(messages, temperature, max_tokens)` (`llm_backend.py`).
- Model: [Qwen2.5-7B-Instruct-AWQ], quantization [AWQ 4-bit / GGUF Q4_K_M], context [8192] tokens.
- Exact command: `[paste the command you ran]`; hardware: [GPU/CPU, RAM].
- Why: instruction-following and JSON reliability at 7B, multilingual coverage (needed for the Armenian/Russian bonus), and 4-bit quantization (lecture topic: LLM.int8 / QLoRA) fits
  consumer hardware. Context budget: prompts use at most ~45% of the context for slide material (`ctx_chars`); longer decks use map-reduce summarization.
- JSON handling: `response_format=json_object` when supported, `<think>` stripping, balanced-brace extraction and one automatic repair retry.

## 4. Slide understanding and retrieval (RAG)
Text is extracted per slide (pypdf / python-pptx); repeating footers and animation builds are removed; each chunk keeps its slide number. Retrieval is **BM25** (sparse retrieval,
as covered in the RAG lecture): slides are short, keyword-dense documents, BM25 needs no embedding model or GPU, and is transparent to debug. Trade-off: no semantic matching (dense retrieval/DPR would
help for paraphrases); a hybrid is future work. The plan prompt receives the summary, the concept map and the top-2 BM25 chunks per concept with `[Slide n]` markers, and must cite slide numbers
(validated in code: invalid numbers are dropped).

## 5. Prompts and agent workflow
Single-purpose prompts (`agents/prompts.py`): summarize, concept_map, lesson_plan, revise_plan, critic, search_queries, justify_resources, email_draft, translate. Rules in the system prompt:
use slide text, cite slide numbers, JSON-only. **Revision:** deterministic checks (minutes sum to the duration, 3-5 objectives, exercise present, recap last, no >20 min of lecturing without interaction,
slide references) plus an LLM critic; up to 2 repair rounds; `force_timing` then guarantees exact minutes. **Grounding:** each segment gets a lexical support score against its cited slides
and a label (`slides` / `partly slides` / `model knowledge`) that is printed in the package.

## 6. Tools
| Tool | Details |
|---|---|
| Slide parsing/retrieval | pypdf, python-pptx, BM25, footer/build cleanup, errors for empty/corrupt/scanned/encrypted/oversize files |
| Web search | Tavily / SearXNG / DuckDuckGo HTML; URLs only from real results; dedupe; liveness check; empty result handled |
| Email | smtplib STARTTLS/SSL, credentials in env vars, validation, header-injection protection, dry-run mode, Markdown attachment |
| Logging/status | JSONL trace per run, `/status`, optional HTML dashboard |

## 7. Evaluation
Hardware/backend: [..]. Real lecture used: [title, N slides].

| # | Test | Result | Evidence |
|---|---|---|---|
| T1 | Functional: upload -> plan -> research -> preview -> email | [PASS/FAIL] | [paste from eval/results.md] |
| T2 | Grounding: [3 claims marked slide/web] | [..] | [Claim 1: slide 12 (verified); Claim 2: [W2] ...] |
| T3 | Failure: corrupted file / scanned PDF | [..] | bot answered "Could not use that file ..." and stayed responsive |
| T4 | Failure: missing/invalid email | [..] | bot asks again; `/send` refused |
| T5 | Failure: web search offline | [..] | package produced with a warning and no links |
| T6 | Latency | [total s] | per-step timings: [..]; tokens [..] |
Also: [vLLM vs llama.cpp comparison table, if you do the bonus]. 37 automated unit tests (fake LLM/Telegram) cover the same failure paths.

## 8. Limitations and future work
No OCR and no figure understanding; lexical grounding is only a proxy for factual support; web pages are not read in full (justifications come from snippets); in-memory sessions;
7B models can produce generic exercises and weaker Armenian. Future: hybrid BM25 + dense retrieval, vision model for figures, persistent sessions, PDF export.

## 9. Academic integrity statement
[Be honest, e.g.: "I used Claude (Anthropic) as a coding assistant for the initial scaffold; I reviewed, ran and modified all code, rewrote the prompts for ..., and added ... myself."]
Sources: ArmLLM Agents materials; Robertson & Zaragoza (BM25); Lewis et al. 2020 (RAG); Karpukhin et al. 2020 (DPR); Liu et al. 2023 (Lost in the Middle); Kwon et al. 2023 (vLLM/PagedAttention);
Qwen2.5 technical report; Dettmers et al. 2022-23 (LLM.int8, QLoRA).
