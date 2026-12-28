"""Words the transcriber should expect, so technical terms and names come out right."""

from __future__ import annotations

import re

SOFTWARE_JOBS = re.compile(
    r"\b(software|develop\w*|engineer\w*|program\w*|coding|front.?end|back.?end|full.?stack|web|mobile|android|ios"
    r"|cloud|devops|sre|data|machine learning|ml|ai|qa|test\w*|sde|architect\w*|tech\w*|react|python|java\w*)\b",
    re.IGNORECASE,
)

# Only words that don't sound like an everyday one: expecting "Git" or "Vue" would spoil "get" and "view".
SOFTWARE = """
JavaScript, TypeScript, Python, Kotlin, Golang, Node.js, Next.js, React, React Native, Angular, Svelte, Redux,
Zustand, Tailwind, HTML, CSS, useState, useEffect, useMemo, useCallback, hydration, server components, closures,
async await, webhook, WebSocket, GraphQL, gRPC, REST API, APIs, JSON, HTTP, OAuth, JWT, CORS, SQL, NoSQL, Postgres,
PostgreSQL, MySQL, MongoDB, Redis, Kafka, RabbitMQ, Elasticsearch, DynamoDB, Firebase, Supabase, Docker, Kubernetes,
Terraform, Jenkins, GitHub, GitLab, CI/CD, AWS, Azure, GCP, EC2, S3 bucket, Lambda function, Vercel, Nginx, Linux,
Django, FastAPI, Spring Boot, Laravel, Pydantic, Jest, Cypress, Playwright, Selenium, ESLint, Webpack, npm,
microservices, load balancer, sharding, idempotent, memoization, middleware, PyTorch, TensorFlow, pandas, NumPy,
scikit-learn, ONNX, LLM, embeddings, LangChain, ChatGPT, Figma, Jira
"""


def expected_words(role: str, topics: str) -> list[str]:
    """Terms from the interview's own topics, plus common software terms when the job is about software."""
    software = SOFTWARE.replace("\n", " ") if SOFTWARE_JOBS.search(f"{role} {topics}") else ""
    named = [term for term in re.split(r"[,;:.()\n]+(?:\s|$)|\s[-–]\s", topics) if _is_term(term)]
    terms = [term.strip() for term in [*named, *software.split(",")]]
    return list(dict.fromkeys(term for term in terms if term))


def _is_term(phrase: str) -> bool:
    """Short phrases with a capital, digit or symbol inside are names. Full sentences are not."""
    words = phrase.split()
    return 1 <= len(words) <= 3 and any(re.search(r"[A-Z0-9+#./]", word) for word in words)
