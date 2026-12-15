# Evaluation results

Backend: `llamacpp`, model `edupilot-local`, context 8192 tokens.

| Test | Result | Notes |
|---|---|---|
| T1 Functional: upload->plan->research->preview->email | PASS | 8 segments, 1 exercise(s), 3 resources |
| T6 Latency | INFO | total 158s; slide_parse 0.97s, summary 7.03s, concept_map 16.23s, plan 44.74s, revision 64.48s, web_research 20.79s, email_draft 3.78s; LLM calls 8, tokens 9530+3199 |
| T2 Grounding: slide refs valid + lexical grounding | PASS | mean grounding 0.56; segment labels {'slides': 6, 'model knowledge': 2}; all slide refs exist: True |
| T3 Failure: corrupted file | PASS | clean error: 'Unsupported or corrupted file. Please upload a PDF (or .pptx) with selectable text.' |
| T4 Failure: invalid email | PASS | blocked: 'Invalid recipient address: 'not-an-email'' |
| T5 Failure: web search returns nothing | PASS | report still produced; warning: Web search returned no results (offline or blocked); the package has no external links. |

### Manually verify (for the report)
Pick 3 claims from the sample output and mark each as slide-based [S#] or web-based [W#] by opening the slide / link. Record them here.
