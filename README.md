# UEI

Describe an engineering problem in your own words. UEI works out what it needs, designs it with real engineering software, and shows a design you can change.

## Put it online

1. Put these files in a GitHub repository.
2. Get a free AI key at https://aistudio.google.com/apikey
3. On https://render.com choose New, then Blueprint, pick the repository, and paste the key where it asks for `UEI_MODEL_KEY`.

Render builds UEI and gives it a public link. Nothing runs on your computer.

## Good to know

- The free Render server is small and sleeps when nobody uses it. The first visit after that takes a minute or more.
- The free Google AI allows only a small number of requests a day for each model. UEI moves to the next model in `UEI_OTHER_MODELS` when one is busy or used up. Billing on the Google key removes most of that limit.
- DWSIM needs a server with at least 2 GB of memory. On such a server, add the variable `DWSIM` with the value `yes` and deploy again.
- The DWSIM MCP endpoint should remain bound to 127.0.0.1:5901. UEI does this and makes a new private token each time it starts.
- Another AI can be used by setting `UEI_MODEL_URL`, `UEI_MODEL` and `UEI_MODEL_KEY`. It must accept the OpenAI format.
- Never put the AI key in the files.
- Designs are kept in the visitor's own browser, not on the server.

Every design is preliminary. A qualified engineer must approve it before anything is built or used.
