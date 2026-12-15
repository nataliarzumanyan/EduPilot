# EduPilot: Agentic Telegram Teaching Assistant

Agentic Telegram Teaching Assistant | Design report
Natali Arzumanyan | AUA Natural Language Processing | December 2026

## 1. Problem and design goals

EduPilot helps instructors turn lecture slides into a teaching package with learning objectives, a timed lesson plan, examples, exercises, a recap and supporting resources. The system uses a local language model for generation, Telegram for interaction and SMTP for email delivery. Its main goals are reproducible slide-based planning, reliable tool integration and explicit approval before sending email.

## 2. Architecture and interaction

The application uses a custom finite-state workflow rather than unrestricted tool selection. This makes the sequence predictable, simplifies debugging and allows individual components to be tested independently. Telegram long polling receives messages, while a per-chat session stores uploaded slides, user parameters and the latest preview.

Telegram Bot API → Session state → Agent orchestrator

Orchestrator → Slide parser / BM25 retrieval • Web search • SMTP email • Trace logger

Orchestrator → OpenAI-compatible local llama.cpp server

The user uploads slides and specifies duration, audience, language and recipient. Commands include /start, /help, /plan, /research, /status and /send; /edit supports revision. The preview and confirmation separate content generation from the external action of sending email.

## 3. Local model and configuration

The deployed model is Qwen2.5-7B-Instruct-GGUF, quantized to Q4_K_M, served by llama.cpp (distribution b13304) under the alias edupilot-local. The context length is 8,192 tokens. The system ran on an Apple Silicon Mac using GPU offloading. Four-bit quantization reduces memory requirements, while instruction tuning supports structured output. The backend wrapper uses an OpenAI-compatible endpoint, allowing the server to be replaced without redesigning the workflow.

Exact launch command (local executable path abbreviated): llama-server -hf Qwen/Qwen2.5-7B-Instruct-GGUF:Q4_K_M --alias edupilot-local -c 8192 -ngl 99 --host 127.0.0.1 --port 8080

## 4. Slide understanding and retrieval

PDF text is extracted with pypdf; PPTX parsing is also implemented. Repeated footers and duplicate animation builds are removed, while original slide numbers are preserved. The real lecture contained 25 PDF pages, of which 24 were retained. BM25 ranks slide text against concept queries. This sparse retrieval method is lightweight and interpretable, but may miss semantically related paraphrases. Retrieved chunks, a summary and a concept map provide context for the lesson-generation prompt.

## 5. Agent workflow and prompts

Ingestion and summary: extract text, retain slide identifiers and summarize the lecture. Long decks can use map-reduce summarization.

Concept mapping: identify concepts and prerequisites in structured JSON, with slide references.

Planning: generate objectives, timed segments, worked examples, exercises and a recap for the requested audience.

Revision: deterministic checks and an LLM critic identify timing, interaction and grounding problems. Timing is normalized to the requested duration; unresolved issues can remain visible as warnings.

Research: generate search queries, retrieve actual URLs through Tavily, remove duplicates and check link availability. Short justifications are based on retrieved snippets, not full-page reading.

Email: draft a professional message and attach the Markdown package. Send only after user confirmation.

Prompts are separated by task. Structured JSON output is parsed and repaired when necessary. Invalid slide references are filtered. Lexical overlap is used to label segments as slides, partly slides or model knowledge; these labels help instructors distinguish source support from generated additions.

## 6. Reliability and tools

The four practical tools are slide parsing/retrieval, web search, SMTP email and logging/status. Credentials are read from environment variables. The bot validates recipient addresses, supports dry-run email, and handles invalid files, unavailable model endpoints and empty search results. JSONL traces and /status expose step timings, warnings and errors. The final demonstration used live Gmail delivery after approval.

## 7. Evaluation

The evaluation harness reported five passing cases; 37 automated tests also passed. The live Telegram demonstration was a separate run on the same lecture topic.

| Case | Result | Evidence |

|---|---|---|

| Functional | PASS | 8 segments; 1 exercise; 3 resources |

| Grounding | PASS | 0.56 lexical score; all references valid |

| Corrupted file | PASS | Rejected with clear error |

| Invalid email | PASS | Sending blocked |

| Empty web search | PASS | Package produced with warning |

Latency: the evaluation reported 158 seconds, 8 LLM calls and 9,530 input / 3,199 output tokens. The final Telegram run reported 316 seconds of LLM processing, 11 calls and 13,724 input / 4,820 output tokens. It returned five resources and successfully delivered email. The saved sample has ten timed segments, four objectives, one listed exercise and a 60-minute timeline.

Manual grounding check against the original lecture: [S6] supports squared loss and gradient descent/BFGS for regression; [S7] supports the comparison of convex classical regression and non-convex neural-network regression; [S12] supports softmax mapping to class probabilities. These checks verify specific slide-based claims, not every generated statement. The saved sample score is 0.47, distinct from the evaluation score of 0.56.

## 8. Limitations and conclusion

The sample repeats some topics and its worked examples lack complete numerical calculations; the exercise does not supply the promised dataset. Lexical grounding is not factual verification. Scanned slides and figures are not interpreted, sessions are in memory, and web access may fail. Future improvements include semantic retrieval, stronger exercise validation, persistent sessions and more efficient revision. EduPilot demonstrates the full requested workflow, but instructor review remains necessary before teaching.

## References and academic integrity

Sources: ArmLLM Agents course materials (github.com/osoblanco/ArmLLM/tree/main/2025/Agents); Robertson and Zaragoza (2009), The Probabilistic Relevance Framework: BM25 and Beyond; Lewis et al. (2020), Retrieval-Augmented Generation; Qwen2.5 model documentation; E. Arakelyan, NN and GOM lecture (2018). AI coding and writing assistance was used during development and report preparation; the author should review and confirm the final disclosure before submission.