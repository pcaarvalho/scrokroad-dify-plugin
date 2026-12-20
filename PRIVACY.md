# Privacy policy: Scrokroad plugin for Dify

**What this plugin sends.** When a Dify app uses a Scrokroad model, the plugin sends the prompt messages, tool definitions and model parameters of that request, with your Scrokroad API key, to the Scrokroad API at `https://api.scrokroad.com/v1` over HTTPS. Validating the key sends one `GET /v1/models` request with the key only.

**What the plugin itself stores.** Nothing. It keeps no logs, caches or copies of prompts, outputs or keys. If you turn on retries or a fallback model, the plugin writes a line to its log each time it tries again. The line has the HTTP status or the type of connection error, the request id if there is one, and either the retry number and the wait time or, if the fallback model is used, its model id. It never has your prompt, your API key or the reply. Your API key is stored by Dify as a secret credential.

**What Scrokroad stores.** "Scrokroad never stores your prompts or completions. They pass through our gateway in memory and are discarded when the request ends." Scrokroad keeps only the billing metadata needed to charge you and show your usage: token counts, model, cost and timestamps. Full policy: https://scrokroad.com/privacy

**Contact:** hello@scrokroad.com
