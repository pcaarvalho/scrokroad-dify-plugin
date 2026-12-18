# Scrokroad model provider for Dify

[![check](https://github.com/pcaarvalho/scrokroad-dify-plugin/actions/workflows/check.yml/badge.svg)](https://github.com/pcaarvalho/scrokroad-dify-plugin/actions/workflows/check.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Scrokroad](https://scrokroad.com/?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-intro) is an OpenAI- and Anthropic-compatible API for open-weight models, including uncensored variants, for security teams, red teamers, researchers and builders. This plugin adds Scrokroad's chat models to Dify through the OpenAI-compatible Chat Completions API (`https://api.scrokroad.com/v1`), with streaming and tool calls.

- **Source repository:** https://github.com/pcaarvalho/scrokroad-dify-plugin
- **Contact:** hello@scrokroad.com

## What it adds beyond a plain endpoint
- **Optional per-key spend limits.** You can give each Scrokroad API key its own spend limit, so a Dify workflow can't run past the budget you set for it.
- **Hold, then settle.** Before a request runs, its maximum cost is held from your prepaid balance; afterwards the actual tokens are charged and the rest returns at once. Your balance never goes negative.
- **Per-request usage.** Every request appears in the Scrokroad console with its tokens and cost. Requests that fail before any output are not charged; internal retries are never charged.

## Setup
1. Create an account at https://scrokroad.com/signup?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-setup and add prepaid credits (USD, $5 to $500 per top-up).
2. Create an API key in the console (keys are shown once and stored only as a hash) and, optionally, set a spend limit on it.
3. In Dify, go to **Settings → Model Provider → Scrokroad**, paste the key and save. The key is checked with `GET /v1/models`, which runs no inference and costs nothing.
4. Pick a model in any LLM node. The **Reasoning Effort** parameter takes the levels published for each model.

## Models
Prices in USD per 1M tokens (input / output), from https://scrokroad.com/pricing?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-models on 2026-12-18. The pricing page is authoritative; it also lists cached-input prices.

| Model id | Name | Reasoning effort | Input / output |
|---|---|---|---|
| `minimax-m3.1-flash` | MiniMax M3.1 Flash | low, high, max | $0.045 / $0.19 |
| `qwen4-35b-uncensored` | Qwen4 35B Uncensored | none, low, medium, high, xhigh, max | $0.105 / $0.33 |
| `deepseek-v4.1-flash-1214` | DeepSeek V4.1 Flash 1214 | low, medium, high, xhigh, max | $0.086 / $0.27 |
| `deepseek-v4.1-flash` | DeepSeek V4.1 Flash | none, low, high, max | $0.10 / $0.60 |
| `deepseek-v4.1-flash-uncensored` | DeepSeek V4.1 Flash 1214 Uncensored | none, low, medium, high, xhigh, max | $0.25 / $0.92 |
| `glm-5.3-flash-uncensored` | GLM-5.3 Flash Uncensored | low, medium, high, xhigh, max | $0.25 / $1.03 |
| `glm-5.3-uncensored` | GLM-5.3 Uncensored | low, medium, high, xhigh, max | $2.10 / $4.10 |
| `kimi-k3.1-pro` | Kimi K3.1 Pro | low, high, max | $1.50 / $7.20 |
| `kimi-k3.1-pro-turbo` | Kimi K3.1 Pro Turbo | low, high, max | $2.20 / $9.80 |
| `kimi-k3.1-pro-uncensored` | Kimi K3.1 Pro Uncensored | low, high, max | $3.10 / $7.50 |

All models have a 1,048,576-token context window. Other callable ids can be added as a custom model (**Add Model**, model id from https://scrokroad.com/models?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-models).

## Uncensored models
"Uncensored" means refusal behaviour removed from the weights; otherwise the same model. Use of every model is governed by the Acceptable Use Policy (https://scrokroad.com/acceptable-use?utm_source=dify-marketplace&utm_medium=plugin&utm_campaign=distribution-1217&utm_content=readme-aup): lawful use, including authorised security work.

## Privacy
See [PRIVACY.md](PRIVACY.md).

## License
MIT
