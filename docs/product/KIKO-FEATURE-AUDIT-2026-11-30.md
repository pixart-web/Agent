# Kiko — auditoria funcional face à lista global de funcionalidades

Data: 30/11/2026. Base: main depois da 0.5.0 (PR #74) e da ronda de dependências (PR #75).
Método: leitura do código (modelos, rotas, serviços, ferramentas registadas, ecrãs) e do
comportamento já testado (testes, percurso desktop). Estados:

- **Feito**: existe no código, com testes ou percurso real.
- **Parcial**: existe uma base, falta parte do que a lista descreve.
- **Em falta**: não existe.
- **Bloqueado**: depende de algo fora do repositório (conta, credenciais, decisão do dono).

## 1. Kiko Core

| Funcionalidade                                      | Estado | Onde                                                                 |
| --------------------------------------------------- | ------ | -------------------------------------------------------------------- |
| Assistente conversacional                           | Feito  | `/conversations`, ecrã "O que vamos fazer?"                          |
| Comandos em linguagem natural                       | Feito  | `/commands`                                                          |
| Supervisor central, planeamento, subtarefas         | Feito  | `supervisor_service`, prompt v4, IA local                            |
| Distribuição por agentes, prioridades, dependências | Feito  | `tasks.agent_id`, `priority`, `task_dependencies`, fluxo de execução |
| Execução em segundo plano, progresso                | Feito  | Celery (`celery`, `ai`), `AiProgress`, `/executions`                 |
| Histórico de comandos e resultados                  | Feito  | Comandos, execuções, histórico de estados                            |
| Recuperação de tarefas com erro                     | Feito  | Repetição automática, `recover_stale_executions`, `stale_run`        |
| Aprovação humana                                    | Feito  | `approval_requests`, ecrã Aprovações                                 |
| Registo e auditoria                                 | Feito  | `audit_logs`, eventos de segurança                                   |

## 2. Agentes especializados

Supervisor, Marketing, Sales, Support e Development existem (`agents/specialists`), cada um
com ferramentas e prompts próprios; o registo permite acrescentar agentes. **Feito.**

## 3. Motor de execução

Registo de ferramentas (78), filas, workers, repetição, idempotência, risco
verde/amarelo/vermelho, validação de permissões, aprovação de ações sensíveis, monitorização.
**Feito.** Comunicação entre agentes: o Supervisor encadeia tarefas por dependências e o
Development delega no Codex; não há mensagens diretas entre agentes. **Parcial** (por desenho).

## 4. Email (Gmail)

| Funcionalidade                                                                    | Estado                               |
| --------------------------------------------------------------------------------- | ------------------------------------ |
| Ler, pesquisar, threads, enviar/responder com aprovação                           | Feito                                |
| Associar ao CRM                                                                   | Feito (`crm.link_email`)             |
| Resumo, classificação por importância, pedidos de clientes, pendentes de resposta | **Em falta**                         |
| Criar tarefas a partir de emails                                                  | **Em falta**                         |
| Ligação a uma conta Gmail real                                                    | Bloqueado (credenciais OAuth Google) |

## 5. Calendário e produtividade

| Funcionalidade                                                              | Estado                        |
| --------------------------------------------------------------------------- | ----------------------------- |
| Consulta, criar/alterar/cancelar com aprovação, disponibilidade (conflitos) | Feito                         |
| Lembretes                                                                   | **Em falta**                  |
| Plano do dia (agenda, tarefas, prazos)                                      | **Em falta**                  |
| Conta Google Calendar real                                                  | Bloqueado (credenciais OAuth) |

## 6. CRM

Empresas, clientes, contactos, pipeline, oportunidades, histórico, notas, atividades,
importação/exportação, ferramentas do Sales Agent: **Feito.**
Propostas, follow-up com data, relatório de atividade comercial: **Em falta.**

## 7. Marketing Autopilot

| Submódulo                           | Estado antes desta ronda                                                                                                                                     |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Brand Intelligence                  | **Em falta**: só existe "company_profile"/"brand_guideline" no conhecimento, uma marca por workspace                                                         |
| Content Studio                      | **Parcial**: campanhas, conteúdos, calendário, estados; sem geração por IA, formatos (carrossel, story, reel), hashtags, CTA, variantes ou aprovação em lote |
| Social Publisher                    | **Em falta**: só se regista uma publicação feita fora                                                                                                        |
| Ads Manager                         | **Em falta**                                                                                                                                                 |
| Performance Intelligence            | **Parcial**: métricas registadas à mão, sem agregação, comparação, recomendações ou relatório                                                                |
| Geração de imagens e vídeo          | Bloqueado: não há modelo local de imagem/vídeo instalado (decisão de recursos)                                                                               |
| Facebook, Instagram, Meta Ads reais | Bloqueado: app Meta, revisão da Meta e tokens das páginas                                                                                                    |

## 8. Desenvolvimento de software

GitHub (repositórios, código, issues, PRs, ramos, ficheiros) e Development Agent: **Feito.**
Codex: implementado mas **desligado por política** (é IA externa; o dono exigiu IA 100% local).

## 9. Automações

Agendadas, por evento (email, calendário, CRM, tarefas, webhook), condições, encadeamento
com profundidade máxima, limites, histórico, falhas: **Feito.** Relatórios automáticos:
**Em falta** (passam a existir com os relatórios de marketing e comerciais).

## 10. Memória e conhecimento

Conhecimento por workspace, por cliente e por projeto, revisões, documentos, pesquisa,
conversas, contexto nos agentes, separação entre empresas: **Feito.**

## 11. Workspaces

Vários workspaces, membros, papéis, convites, isolamento, MFA obrigatório, administração da
plataforma: **Feito.** Equipas dentro de um workspace: **Em falta.**

## 12–13. Integrações e ecossistema Pixart

| Integração                    | Estado                                                                                   |
| ----------------------------- | ---------------------------------------------------------------------------------------- |
| OpenAI                        | **Fora por decisão do dono** (IA 100% local com Ollama)                                  |
| GitHub                        | Feito                                                                                    |
| Codex                         | Desligado por política (IA externa)                                                      |
| Gmail, Calendar               | Feito com conta de simulação; conta real bloqueada por credenciais                       |
| Facebook, Instagram, Meta Ads | **Em falta** → nesta ronda: contrato e simulação local; real bloqueado                   |
| Web Content Flow              | Contrato `pixart-integration/1` pronto; o WCF ainda não tem API                          |
| Kiko Solo                     | Feito (web + app macOS)                                                                  |
| Kiko Embedded                 | **Parcial**: eventos assinados das apps; falta a API para uma app pedir trabalho ao Kiko |

## 14. Segurança

A tabela de comportamento corresponde ao motor: criar/analisar/preparar/planear são
automáticos (verde); publicar, anúncios, orçamentos e operações financeiras ficam sujeitos a
aprovação (amarelo/vermelho). Falta aplicar a mesma regra às publicações sociais e aos
anúncios, que ainda não existiam. Autenticação, RBAC, MFA, credenciais cifradas, isolamento,
auditoria: **Feito.**

## 15. Infraestrutura

Next.js, FastAPI, PostgreSQL, Redis, Celery, Alembic, Docker Compose: **Feito.**
Reverse proxy: o staging preparado usa Caddy; a lista indica Traefik (o da Nodera) — decisão
na publicação. Domínio `kiko.pixart.pt`, HTTPS e instalação na Nodera: **não verificável
daqui e não autorizado** (sem deploy nem DNS). A instalação "reportada como concluída" na
Nodera não foi confirmada nesta auditoria.

## 16. Plano desta ronda

1. **Marketing Autopilot**: marcas (Brand Intelligence), Content Studio com IA local
   (formatos, hashtags, CTA, variantes, calendário editorial, aprovação em lote), Social
   Publisher (contas, fila, publicação após aprovação, erros, métricas), Ads Manager
   (propostas, públicos, orçamentos, ativação só com aprovação), Performance Intelligence
   (agregação, comparação, melhores conteúdos, recomendações e relatório por empresa).
2. **Email**: triagem por IA local (resumo, importância, tipo de pedido, pendente de
   resposta) e criar tarefa a partir de um email.
3. **Produtividade**: lembretes e o plano do dia.
4. **CRM**: propostas, follow-up e relatório comercial.
5. **Workspaces**: equipas. **Kiko Embedded**: pedidos assinados de apps Pixart.

As ligações reais (Meta, Google) ficam com fornecedor de simulação local claramente
identificado no ecrã e com o fornecedor real escrito contra a API pública, desligado até
haver credenciais.

## 17. Result of this round (0.6.0)

Implemented: items 1–5 of the plan above (PRs #76 and #84), local image generation with
FLUX.2 Klein through the local runtime, and the "O seu dia" plan. Still outside the repository
and pending the owner: Meta (Facebook, Instagram, Meta Ads) and Google (Gmail, Calendar) real
credentials; Apple Developer signing; staging/production deployment and the Nodera/Traefik
publication; video generation (no local video model).
