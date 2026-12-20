# Privacy policy: Scrokroad plugin for Dify

**What this plugin sends.** When a Dify app uses a Scrokroad model, the plugin sends the prompt messages, tool definitions and model parameters of that request, with your Scrokroad API key, to the Scrokroad API at `https://api.scrokroad.com/v1` over HTTPS. Validating the key sends one `GET /v1/models` request with the key only.

**What the plugin itself stores.** Nothing. It keeps no logs, caches or copies of prompts, outputs or keys. If you turn on retries or a fallback model, it writes a line to the plugin log for each failed attempt, with the HTTP status, the request id and the model id only. Your API key is stored by Dify as a secret credential.

**What Scrokroad stores.** "Scrokroad never stores your prompts or completions. They pass through our gateway in memory and are discarded when the request ends." Scrokroad keeps only the billing metadata needed to charge you and show your usage: token counts, model, cost and timestamps. Full policy: https://scrokroad.com/privacy

**Contact:** hello@scrokroad.com
