---
title: SeenInAI
emoji: 👁️
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# SeenInAI — AI Visibility Audit Platform

© 2026 Prayag Maru. All rights reserved.

## Environment Variables
Configure these in your cloud host (Hugging Face Spaces Secrets / Railway / Render):
- `GROQ_API_KEY` (required)
- `GEMINI_API_KEY` (recommended for live Gemini visibility audits in cloud mode)

## Local Run
```bash
python app.py
```
Opens at `http://localhost:8000`.
