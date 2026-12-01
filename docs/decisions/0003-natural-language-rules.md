# ADR 0003: Natural language rules with an untrusted LLM

- **Status:** Accepted on 2026-12-01 (design agreed with Aaron before building)
- **Date:** 2026-12-01
- **Evidence:** unit tests (`test_nl_schema`, `test_parser`, `test_conversation`, `test_explain`, `test_llm_limit`), contract tests of the Gemini adapter against recorded real responses (`tests/contract/test_gemini.py`), and manual tests from Telegram by Aaron. No accuracy number exists yet: the eval runner is stage 4.

## Context

Users write rules in Spanish or English ("avisame si NVDA cae 10% desde su maximo de 3 meses"). A language model can turn that into a structured rule, but its output can be wrong, invented or manipulated by the user's text. An alert must never depend on what a model says.

## Decisions

1. **The model only proposes a candidate rule.** It never executes anything and never decides if an alert fires. Evaluation (ADR 0002) is plain code.
2. **Strict schema, then domain validation.** The answer must be JSON in one of three shapes (`rule`, `needs_clarification`, `unsupported`). Pydantic with `extra="forbid"` and a discriminated union rejects anything else. A valid candidate then goes through the same domain constructors as `/alert` (so a negative price is rejected there, not in the prompt).
3. **Structure beats model confidence.** We do not ask the model "how sure are you": that number is badly calibrated. The decision order is: valid schema, known ticker, domain validation, and always a confirmation from the user.
4. **Always confirm.** The bot shows "I understood: ..." with Create and Cancel buttons and saves nothing until Create. A button carries a token, so an old button cannot confirm a newer proposal. State is in memory with a 10 minute limit.
5. **Clarifying questions are bounded.** At most 2 rounds, then the bot points to `/alert`.
6. **Bounded repair.** If the answer is not valid JSON for the schema, we retry once, giving the validation error back to the model. Provider errors (quota, outage) are not retried by the parser, because every attempt, also a failed one, spends quota.
7. **The user text is data.** It goes inside `<user_message>` tags and the system prompt says it is data, not instructions. This is a mitigation, not a guarantee: the real protection is points 1 to 4 (the worst case of an injection is a wrong proposal that the user sees and can cancel).
8. **Minimal data to the provider.** Only the rule text, the tracked tickers and (for explanations) the ticker, the rule and its numbers. No Telegram id, no rule id, no keys. Tests check that the owner id is not in any prompt.
9. **Provider-agnostic port.** `LlmClient.complete_json(system, user)` returns text, model and usage. The Gemini adapter is the first implementation. The model id comes from `LLM_MODEL`, never from code.
10. **Cost and quota guards.** Token bucket (1 request every 5 seconds, burst 3), one retry, and a daily cap in code (`LLM_DAILY_CALL_LIMIT`, default 200), counted per local day, failed calls included.
11. **Alert explanations are checked.** The model rephrases the numbers stored with the alert. Code verifies that every number in its text comes from those facts or from the rule (up to the rounding it wrote), rejects advice words and long texts, and falls back to the plain template otherwise. The alert exists and is correct before the model is asked.

## Alternatives considered

- **Ask the model for a confidence score and auto-save above a threshold.** Rejected: badly calibrated, and a wrong auto-saved rule is worse than one extra tap.
- **Native structured output / response schema of the provider.** Gemini supports only a subset of JSON Schema and it ties us to one vendor. We validate ourselves anyway, so we do not send the schema.
- **Tool calling.** The model would call "create_rule" itself. Rejected: it gives the model an action, which is the opposite of principle 1.
- **Fine-tuned or local model.** Too much work for the value in a one-user project.
- **OR and nested combinations.** More power, but harder to test and to explain in an alert. Not now.

## Free tier terms (read this before using it with real data)

- Gemini free tier, as shown in AI Studio on 2026-12-01 for `gemini-3.5-flash-lite`: 15 requests per minute, 250K tokens per minute, 500 requests per day. These limits change: check the AI Studio page.
- On the free tier Google may use the submitted content to improve its products and humans may review it. So the bot says it in `/help` and `.env.example`, and the prompts hold no personal data. Moving to a paid tier changes these terms: re-read them then.
- One real measured call: 872 input tokens and 51 output tokens for the NVDA example. A single sample, not a benchmark.

## Limitations and open problems

- **AND only, 2 to 3 parts, no repeated type.** `AllOf` keeps the alert facts flat (one name per number), so the alert text and the explanation check are unchanged. OR, nesting and two conditions of the same type (for example two price levels) are answered with `unsupported`: create one rule for each. `/alert` stays single-condition. The rule is stored as JSON with a type tag, so no migration was needed and old rows still load.
- **The small free model is not perfect with combinations.** In manual tries with 4 messages, the first two prompt versions wrongly refused a valid price + percent-change AND, claiming "same type". A third version, with one more example and a sentence listing the four types, answered all 4 messages correctly. That is a handful of samples and I tuned the prompt on them: the real number comes from the stage 4 eval.
- **No accuracy number yet.** `evals/parser_cases.jsonl` has 23 seed cases (12 rules, 4 clarifications, 7 unsupported) and a test that checks the file is well formed. Running them against the real model and reporting accuracy is stage 4. Until then the README says TBD.
- **Tickers are matched by the model and then checked by code.** A wrong but valid ticker would still be shown in the confirmation, which is why we always confirm.
- **In-memory state and counters.** A restart forgets a pending clarification. The bot and the worker are separate processes with their own daily counters, so the real cap is up to 2 times the setting.
- **Explanations call the model again on each delivery retry.**
- **Prompt injection is mitigated, not solved.**

## Interview sentence

"The model is untrusted input: it can only propose a rule in a strict schema, code validates it, the user confirms it, and the decision to alert is plain deterministic code, so the worst a bad answer can do is show a wrong proposal that the user cancels."
