# Scrokroad model provider for Dify

[![check](https://github.com/pcaarvalho/scrokroad-dify-plugin/actions/workflows/check.yml/badge.svg)](https://github.com/pcaarvalho/scrokroad-dify-plugin/actions/workflows/check.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Scrokroad](https://scrokroad.com/?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-intro) is an uncensored model provider for Dify, with uncensored DeepSeek, GLM, Kimi and Qwen open-weight models and a 1M-token context. Original DeepSeek, Kimi and MiniMax models are available too. It is an OpenAI- and Anthropic-compatible API for security teams, red teamers, researchers and builders. This plugin adds Scrokroad's chat models to Dify through the OpenAI-compatible Chat Completions API (`https://api.scrokroad.com/v1`), with streaming and tool calls.

- **Source repository:** https://github.com/pcaarvalho/scrokroad-dify-plugin
- **Contact:** hello@scrokroad.com

## What it adds beyond a plain endpoint
- **Optional per-key spend limits.** You can give each Scrokroad API key its own spend limit, so a Dify workflow can't run past the budget you set for it.
- **Hold, then settle.** Before a request runs, its maximum cost is held from your prepaid balance; afterwards the actual tokens are charged and the rest returns at once. Your balance never goes negative.
- **Optional retries.** Set **Retries** (0 to 3, off by default) on a model and the plugin sends a call again after a failed connection, HTTP 429 or a 5xx error, waiting as long as the API's `Retry-After` header asks, up to 60 seconds in total.
- **Optional fallback model.** Choose a **Fallback Model** (off by default) and, if the first model is at capacity or returns a 5xx error, the plugin sends the call once to the second one, at that model's price.
- **Per-request usage.** Every request appears in the Scrokroad console with its tokens and cost. Requests that fail before any output are not charged; internal retries are never charged.

## Setup
1. Create an account at https://scrokroad.com/signup?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-setup and add prepaid credits (USD, $5 to $500 per top-up).
2. Create an API key in the console (keys are shown once and stored only as a hash) and, optionally, set a spend limit on it.
3. In Dify, go to **Settings → Model Provider → Scrokroad**, paste the key and save. The key is checked with `GET /v1/models`, which runs no inference and costs nothing.
4. Pick a model in any LLM node. The **Reasoning Effort** parameter takes the levels published for each model.

## Retries and fallback
Both settings are off until you set them, and both work only before any output has started.

Without them, an error is shown in Dify as a short message with the request id, for example: "Scrokroad: deepseek-v4.1-flash is at capacity right now. Try again shortly or pick another model (HTTP 429, request id ...)."

**Suggested for chat apps:** if you see "temporarily unavailable" or "at capacity", set **Retries** to 1 or 2, or choose a **Fallback Model** (for example `deepseek-v4.1-flash-1214`, which had no errors in our measurements). Those errors come before any output, and a request that failed before any output is not charged.

**Reasoning Effort.** The level is sent only when the parameter is switched on; switched off, the model uses its own default. Since 0.0.3, switching it on starts at `low` instead of `high`. One case changes without you touching it: a workflow Agent node saved without any model parameters runs with the plugin's defaults (Dify 1.21.0), so it goes from `high` to `low`. To keep a level, choose it in the node.

**Shorter wait:** On the models that offer `none` (`deepseek-v4.1-flash-1214`, `deepseek-v4.1-flash`, `deepseek-v4.1-flash-uncensored`, `qwen4-35b-uncensored`), setting it to `none` turns reasoning off, so the model does not spend time reasoning before it answers.

| What happened | Retried | Sent to the fallback model |
|---|---|---|
| Connection could not be opened | Yes | No, it would fail the same way |
| HTTP 429, model at capacity | Yes, after `Retry-After` | Yes |
| HTTP 429, your rate or concurrency limit | Yes, after `Retry-After` | No, the limit is on your account |
| HTTP 5xx, except timeouts | Yes | Yes |
| Timeout (read timeout, HTTP 504), or connection lost mid-request | No | No |
| HTTP 400, 401, 402, 403, 404 | No | No |
| Error event in the HTTP 200 stream before any output: model unavailable or at capacity | Yes | Yes |
| Error event after output has started, or a timeout event | No | No |

- **Billing.** Every attempt is a separate request. A request that failed before any output is not charged. A request that timed out or lost its connection may have run and been billed, so the plugin never repeats it. Your Scrokroad console lists each attempt with its charge.
- **Nothing is hidden.** If the call fails in the end, the error lists every attempt with its status and request id. If a retry or the fallback succeeds, the plugin log has one line for each failed attempt.
- **Which model answered.** Dify receives the id of the model that answered, so tokens and price follow that model.
- **Settings.** The fallback model gets only the parameters it accepts: `max_tokens` is capped at its limit, and a Reasoning Effort level it does not have is left out.
- These two settings are available on the models listed below, not on custom model ids.

## When a reply is cut
A model that reaches **Max Tokens** stops mid-answer, and the LLM node still ends as a success. Its **Structured Output** option repairs broken JSON (checked in Dify 1.21.0), so a cut answer can come out as a valid object with fields missing or shortened. If the next step depends on a complete answer, check the LLM node's `finish_reason` variable: `stop` is complete, `length` was cut.

## Models
Prices in USD per 1M tokens (input / output), from https://scrokroad.com/pricing?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-models on 2026-12-18; GLM-5.4 Uncensored at its launch in December 2026. The pricing page is authoritative; it also lists cached-input prices.

| Model id | Name | Reasoning effort | Input / output |
|---|---|---|---|
| `minimax-m3.1-flash` | MiniMax M3.1 Flash | low, high, max | $0.045 / $0.19 |
| `qwen4-35b-uncensored` | Qwen4 35B Uncensored | none, low, high, xhigh, max | $0.105 / $0.33 |
| `deepseek-v4.1-flash-1214` | DeepSeek V4.1 Flash 1214 | none, low, medium, high, xhigh, max | $0.086 / $0.27 |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | none, low, high, max | $0.10 / $0.60 |
| `deepseek-v4.1-flash-uncensored` | DeepSeek V4.1 Flash 1214 Uncensored | none, low, medium, high, xhigh, max | $0.25 / $0.92 |
| `glm-5.3-flash-uncensored` | GLM-5.3 Flash Uncensored | low, medium, high, xhigh, max | $0.25 / $1.03 |
| `glm-5.3-uncensored` | GLM-5.3 Uncensored | low, medium, high, xhigh, max | $2.10 / $4.10 |
| `glm-5.4-uncensored` | GLM-5.4 Uncensored | low, high, max | $2.60 / $4.90 |
| `kimi-k3.1-pro` | Kimi K3.1 Pro | low, high, max | $1.50 / $7.20 |
| `kimi-k3.1-pro-turbo` | Kimi K3.1 Pro Turbo | low, high, max | $2.20 / $9.80 |
| `kimi-k3.1-pro-uncensored` | Kimi K3.1 Pro Uncensored | low, high, max | $3.10 / $7.50 |

All models have a 1,048,576-token context window. Other callable ids can be added as a custom model (**Add Model**, model id from https://scrokroad.com/models?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-models).

## Uncensored models
"Uncensored" means refusal behaviour removed from the weights; results can differ from the original model. Use of every model is governed by the Acceptable Use Policy (https://scrokroad.com/acceptable-use?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-aup): lawful use, including authorised security work.

## Privacy
See [PRIVACY.md](PRIVACY.md).

## License
MIT
