
# EduPilot — Agentic Telegram Teaching Assistant

**Author:** Natali Arzumanyan  
**University:** American University of Armenia  
**Course:** Natural Language Processing (NLP)  
**Semester:** Fall 2026

## Project Overview

EduPilot is an AI-powered Telegram teaching assistant designed to help educators prepare structured teaching materials from existing lecture slides.

The system uses a locally hosted Large Language Model (LLM), Retrieval-Augmented Generation (RAG), automated lesson planning, web research, and email integration to generate ready-to-use teaching packages.

The user uploads lecture slides, specifies the lesson duration, target audience, preferred language, and email address. EduPilot generates a teaching package, presents a preview, and sends it by email only after explicit user confirmation.

## Demo Video

[Watch the EduPilot Demonstration](https://drive.google.com/file/d/1HatRkTylDV3Q13B6g9Cma0Ok1IQsJIyp/view?usp=drive_link)

The demonstration presents the complete workflow, including lecture slide upload, lesson planning, supporting resource retrieval, preview generation, user confirmation, and email delivery.

## Project Deliverables

- [Design Report (PDF)](docs/EduPilot_design_report_Natali.pdf)
- [Design Report (Markdown)](docs/design_report.md)
- [Sample Teaching Package](examples/sample_output.md)
- [Evaluation Results](eval/results.md)

## Main Features

- PDF and PPTX lecture slide processing.
- Locally hosted LLM inference.
- BM25-based Retrieval-Augmented Generation.
- Lecture summarization and concept extraction.
- Structured lesson plans with customizable duration.
- Learning objectives, worked examples, exercises, and recap.
- Automated plan validation and revision.
- Supporting web resource retrieval through Tavily.
- Multilingual teaching package generation.
- Telegram-based user interaction.
- Email delivery with explicit user confirmation.
- Execution tracing, error handling, and performance monitoring.

## System Architecture

```text
                     Telegram User
                           |
                     Telegram Bot
                           |
                  Session State Machine
                           |
                   Agent Orchestrator
                           |
        +------------------+------------------+
        |                  |                  |
   Slide Processing    Local LLM        Web Research
   PDF / PPTX          llama.cpp           Tavily
        |                  |                  |
   BM25 Retrieval     Plan Generation    Real Resources
        |                  |                  |
        +------------------+------------------+
                           |
                  Validation and Revision
                           |
                   Teaching Package
                           |
                     User Preview
                           |
                   User Confirmation
                           |
                    Gmail Delivery
```

The system follows a modular architecture that separates user interaction, language model inference, document processing, retrieval, planning, validation, web research, and email delivery.

## Technologies Used

| Component | Technology |
|---|---|
| Programming language | Python |
| User interface | Telegram Bot API |
| Local LLM | Qwen2.5-7B-Instruct |
| Quantization | Q4_K_M (GGUF) |
| Inference backend | llama.cpp |
| Alternative backend | vLLM |
| Retrieval | BM25 |
| PDF processing | pypdf |
| PPTX processing | python-pptx |
| Web research | Tavily |
| Email delivery | Gmail SMTP |
| Testing | Python unittest |
| Execution monitoring | JSONL traces |

## 1. Installation and Setup

Clone the repository:

```bash
git clone https://github.com/nataliarzumanyan/EduPilot.git
cd EduPilot
```

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the required dependencies:

```bash
python -m pip install -r requirements.txt
```

Create the local configuration file:

```bash
cp .env.example .env
```

Configure `.env` using your own credentials and settings.

Required configuration includes:

- Telegram bot token.
- Local LLM endpoint and model name.
- Tavily API key.
- Gmail SMTP credentials.
- Email delivery mode.
- Authorized Telegram chat IDs, if access restriction is required.

Create a Telegram bot using the official [BotFather](https://t.me/BotFather) service.

Real credentials are intentionally excluded from this repository.

## 2. Start the Local LLM

### Option A: llama.cpp (Recommended)

The implementation was demonstrated using Qwen2.5-7B-Instruct with Q4_K_M quantization through llama.cpp on an Apple Silicon Mac.

Start the local model server:

```bash
llama-server \
  -hf Qwen/Qwen2.5-7B-Instruct-GGUF:Q4_K_M \
  --alias edupilot-local \
  -c 8192 \
  -ngl 99 \
  --host 127.0.0.1 \
  --port 8080
```

Configure the corresponding settings in `.env`:

```ini
LLM_BACKEND=llamacpp
LLM_BASE_URL=http://localhost:8080/v1
LLM_MODEL=edupilot-local
LLM_CONTEXT_TOKENS=8192
WEB_SEARCH_PROVIDER=tavily
```

Verify that the model server is ready:

```bash
curl http://127.0.0.1:8080/health
```

Expected response:

```json
{"status":"ok"}
```

### Option B: vLLM

The architecture also supports vLLM through an OpenAI-compatible API.

For compatible NVIDIA GPU environments:

```bash
pip install vllm
```

```bash
vllm serve Qwen/Qwen2.5-7B-Instruct-AWQ \
  --quantization awq \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.85 \
  --port 8000
```

Update the LLM backend, endpoint, model name, and context settings in `.env` accordingly.

The final live demonstration and reported results use llama.cpp. vLLM is provided as an alternative backend.

## 3. Run EduPilot

Keep the local LLM server running.

Open a separate terminal, activate the virtual environment, and start the Telegram bot:

```bash
source .venv/bin/activate
python bot.py
```

Open your configured bot in Telegram and follow these steps:

1. Send `/start`.
2. Upload a PDF or PPTX lecture file.
3. Send `/plan`.
4. Specify the lesson duration.
5. Specify the target audience.
6. Select the preferred language.
7. Enter the recipient's email address.
8. Wait for the teaching package preview.
9. Review the generated content.
10. Confirm email delivery.

Alternatively, provide all parameters in one command:

```text
/plan duration=60 audience="Undergraduate Data Science students studying NLP" language=en email=your_email@example.com
```

## 4. Telegram Commands

| Command | Description |
|---|---|
| `/start` | Start the bot and view introductory instructions. |
| `/help` | Display available commands and limitations. |
| `/plan` | Generate a complete teaching package. |
| `/research` | Retrieve relevant supporting web resources. |
| `/status` | Display execution status, timings, warnings, and token usage. |
| `/edit <instruction>` | Revise the generated teaching package. |
| `/send` | Confirm and send the previewed package by email. |
| `/cancel` | Cancel the current result while retaining uploaded slides. |

Supported language options:

- `en` — English
- `hy` — Armenian
- `ru` — Russian
- `en+hy` — English and Armenian

Non-English packages are initially generated in English for grounding checks and subsequently translated. If translation fails, the system returns the English version with a warning.

## 5. Agent Workflow

### Step 1: Slide Processing

The system extracts text from PDF or PPTX lecture slides, removes repeated content, and preserves original slide references.

The extracted text is divided into searchable chunks and indexed using BM25.

### Step 2: Lecture Understanding

The local LLM generates a lecture summary and identifies the main concepts, their prerequisites, and relevant slide numbers.

### Step 3: Retrieval-Augmented Generation

BM25 retrieves relevant slide chunks for the identified concepts.

These chunks are supplied to the LLM as additional context, helping the generated teaching materials remain connected to the original lecture.

### Step 4: Lesson Planning

The system generates a structured teaching plan containing:

- Learning objectives.
- Timed lesson segments.
- Relevant slide references.
- Worked examples.
- Interactive exercises.
- Discussion activities.
- Final recap.

### Step 5: Validation and Revision

The generated plan is checked for structural and instructional requirements, including:

- Correct total lesson duration.
- At least three learning objectives.
- Presence of interactive exercises.
- Appropriate slide references.
- Introduction and final recap.
- Limits on uninterrupted lecturing.

An LLM-based critic identifies additional quality issues. The system performs a limited number of revision rounds and records unresolved quality notes when necessary.

### Step 6: Web Research

The LLM generates relevant search queries based on the lecture content.

The web search tool retrieves real supporting resources, removes duplicate results, checks URL availability, and generates short explanations of their teaching relevance.

Resource URLs originate from search results rather than being invented by the LLM.

### Step 7: Preview and Email Delivery

The final teaching package is formatted as a Markdown document and presented to the user.

Email delivery is performed only after explicit confirmation through Telegram.

## 6. Evaluation and Results

The system was evaluated using automated unit tests, functional evaluation cases, manual grounding checks, and a complete live Telegram demonstration.

### Automated Testing

A total of 37 automated tests were executed successfully.

| Metric | Result |
|---|---|
| Total tests | 37 |
| Passed | 37 |
| Failed | 0 |
| Execution time | Approximately 2.75 seconds |

Run the automated tests:

```bash
python -m unittest discover -s tests -t .
```

### Functional Evaluation

| Test Case | Result |
|---|---|
| Complete teaching package generation | PASS |
| Slide grounding and reference validation | PASS |
| Corrupted PDF handling | PASS |
| Invalid email address handling | PASS |
| Web search failure handling | PASS |

The recorded functional evaluation took approximately 158 seconds and produced a lexical grounding score of 0.56.

Detailed results are available in [eval/results.md](eval/results.md).

### Final Live Demonstration

The final live demonstration used lecture slides covering optimization topics for undergraduate Data Science students studying NLP.

| Metric | Result |
|---|---|
| Extracted slides | 24 |
| Requested lesson duration | 60 minutes |
| Language | English |
| Supporting web resources | 5 |
| LLM calls | 11 |
| Input tokens | 13,724 |
| Output tokens | 4,820 |
| LLM processing time | Approximately 316 seconds |
| Reported execution errors | None |
| Email delivery | Successful |

The complete workflow successfully generated a teaching package, retrieved external resources, presented a preview, and delivered the package through Gmail after user confirmation.

The evaluation also identified limitations in the completeness of some generated examples and repetition within lesson segments. These are discussed in the design report.

### Additional Evaluation Commands

To reproduce a live evaluation:

```bash
python eval/run_eval.py --slides examples/sample_slides.pdf
```

To generate a teaching package through the command-line interface:

```bash
python scripts/run_cli.py examples/sample_slides.pdf \
  --duration 60 \
  --audience "Undergraduate Data Science students" \
  --out examples/sample_output.md
```

Live evaluation requires an active local LLM server and internet access for web research.

## 7. Repository Structure

```text
EduPilot/
├── agents/             # Agent orchestration and prompts
├── tools/              # Slide, retrieval, search and email tools
├── tests/              # Automated unit tests
├── scripts/            # CLI, monitoring and evaluation utilities
├── eval/               # Evaluation scripts and results
├── examples/           # Example slides and teaching package
├── docs/               # Design report and documentation
├── bot.py              # Telegram bot entry point
├── config.py           # System configuration
├── llm_backend.py      # Local LLM interface
├── session.py          # Session management
├── .env.example        # Environment configuration template
├── .gitignore          # Excluded local and private files
├── requirements.txt    # Python dependencies
└── README.md           # Project documentation
```

## 8. Safety and Reliability

The system includes several mechanisms to improve reliability and protect user information:

- Credentials are stored in environment variables.
- Private configuration files are excluded from Git.
- Email addresses are validated before sending.
- Email delivery requires explicit user confirmation.
- Duplicate email sending is prevented.
- Optional Telegram chat restrictions limit unauthorized access.
- Invalid, corrupted, and unsupported files are handled.
- LLM connection failures and malformed JSON responses are handled.
- Web search failures produce warnings instead of stopping the entire workflow.
- Dry-run email mode supports testing without sending actual emails.
- Execution traces support debugging and performance analysis.

For safe testing, use:

```ini
EMAIL_DRY_RUN=true
```

To enable actual email delivery after configuring SMTP:

```ini
EMAIL_DRY_RUN=false
```

## 9. Limitations and Future Improvements

Although EduPilot successfully demonstrates the complete agentic teaching workflow, several limitations remain:

- Scanned slides without extractable text are not supported.
- Images, diagrams, and mathematical figures are not directly interpreted.
- Local LLM inference can require several minutes.
- Smaller language models may generate repetitive or incomplete examples.
- Lexical grounding measures word overlap rather than full semantic correctness.
- Armenian translation quality may vary.
- Web resource descriptions rely primarily on search result snippets.
- Sessions are stored in memory and are lost when the bot restarts.

Potential future improvements include OCR support, multimodal slide understanding, semantic grounding evaluation, persistent session storage, stronger multilingual models, and faster inference.

## 10. References and Acknowledgements

- [ArmLLM Course Materials](https://github.com/osoblanco/ArmLLM)
- [Qwen2.5-7B-Instruct](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [vLLM](https://github.com/vllm-project/vllm)
- [Telegram Bot API](https://core.telegram.org/bots/api)
- [Tavily Documentation](https://docs.tavily.com/)
- [pypdf Documentation](https://pypdf.readthedocs.io/)
- [python-pptx Documentation](https://python-pptx.readthedocs.io/)

AI-assisted development was used during implementation, debugging, and documentation. The academic integrity disclosure and additional implementation details are provided in the design report.

---

Developed by Natali Arzumanyan for the Natural Language Processing course at the American University of Armenia, Fall 2026.
