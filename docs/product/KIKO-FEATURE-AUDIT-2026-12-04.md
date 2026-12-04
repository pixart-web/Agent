# Kiko — as 25 propostas de autonomia (0.7.0)

Data: 04/12/2026. Base: ramo `feat/kiko-autonomous-ecosystem` sobre o main da 0.6.0.
Substitui, para estas áreas, a auditoria de 30/11 (`KIKO-FEATURE-AUDIT-2026-11-30.md`), que
continua válida para o resto.

Estados:

- **Feito**: existe no código, com testes e percurso real neste Mac.
- **Feito (simulação)**: funciona de ponta a ponta em modo de simulação claramente
  identificado; o cliente real está escrito e testado contra respostas simuladas, falta só a
  conta/credenciais.
- **Precisa de credenciais**: código pronto, mas só se pode provar com uma conta real.

Regra transversal: tudo o que o Kiko faz sozinho passa pelo modelo de segurança existente
(comando → Supervisor → aprovações para ações amarelas e vermelhas → auditoria). A IA é 100%
local (Ollama Gemma 4; Whisper `small` para voz).

## A. Autonomia

| #   | Proposta                  | Estado | Onde / como se testa                                                                                             |
| --- | ------------------------- | ------ | ---------------------------------------------------------------------------------------------------------------- |
| 1   | Objetivos                 | Feito  | Autonomia → Objetivos. Plano em passos multi-agente pela IA local (testado: 6 passos, 43 s), check-ins, revisão. |
| 2   | Ciclo proativo            | Feito  | Agendador a cada 15 min, 11 verificações (propostas, oportunidades, emails, faturas, tickets, incidentes, …).    |
| 3   | Confiança progressiva     | Feito  | Autonomia → Confiança. Modo pedir/automático, horário, limite diário e valor. Oferta após 5 aceitações seguidas. |
| 4   | Memória de preferências   | Feito  | Autonomia → Memória. Entra no contexto dos agentes; editável e apagável.                                         |
| 5   | Verificação de resultados | Feito  | Depois de enviar email, criar evento ou issue, o Kiko relê com a ferramenta de leitura e regista o veredicto.    |
| 6   | Passagens entre agentes   | Feito  | Autonomia → Passagens. Ex.: oportunidade ganha → projeto para o agente de Projetos.                              |

## B. Novos agentes

| #   | Proposta          | Estado | Notas                                                                                                    |
| --- | ----------------- | ------ | -------------------------------------------------------------------------------------------------------- |
| 7   | Operações         | Feito  | Monitores HTTP, SSL e pasta de backups; incidentes abrem e fecham sozinhos. Testado com pasta local.     |
| 8   | Finanças          | Feito  | Faturas de propostas aceites, despesas recorrentes, lembretes de atraso. Testado em simulação (150 €).   |
| 9   | Projetos          | Feito  | Horas, resumo semanal, relatório por modelo ou IA local (no ecrã do projeto).                            |
| 10  | Suporte omnicanal | Feito  | Tickets de email, WhatsApp, widget e manual; SLA; sugestão de resposta pela IA local (testada em pt-PT). |

## C. Integrações

| #   | Proposta                                   | Estado                 | O que falta para uso real                                                                                         |
| --- | ------------------------------------------ | ---------------------- | ----------------------------------------------------------------------------------------------------------------- |
| 11  | WhatsApp Business                          | Feito (simulação)      | Conta Meta Business, número, `access_token`, `app_secret`, `verify_token`, URL pública para o webhook.            |
| 12  | Faturação certificada PT                   | Feito (simulação)      | Conta InvoiceXpress, Moloni ou Vendus e chave de API. A simulação numera `KIKO-<ano>/<n>` e não tem valor fiscal. |
| 13  | WordPress / WooCommerce                    | Precisa de credenciais | Utilizador e _application password_ do site (WooCommerce usa a mesma autenticação).                               |
| 14  | Microsoft 365 / Drive / OneDrive / Dropbox | Precisa de credenciais | Microsoft: registo de app no Entra (client id/secret, redirect). Drive/OneDrive/Dropbox: token de acesso.         |
| 15  | LinkedIn / TikTok / Google Ads             | Precisa de credenciais | Interruptores `*_INTEGRATION_ENABLED` e tokens; até lá usam a simulação do Autopilot.                             |
| 16  | Reuniões com Whisper                       | Feito                  | Modelo `small` local (~480 MB, descarregado uma vez). Atas e ações → comandos.                                    |

## D. Ecossistema

| #   | Proposta              | Estado | Notas                                                                                                        |
| --- | --------------------- | ------ | ------------------------------------------------------------------------------------------------------------ |
| 17  | SSO (OpenID Connect)  | Feito  | Kiko como fornecedor de identidade, ecrã de consentimento, chaves RS256 locais. Falta ligar cada app Pixart. |
| 18  | Eventos e webhooks    | Feito  | Eventos, regras evento → comando, webhooks assinados com repetição. Testado com recetor local.               |
| 19  | Widget                | Feito  | Chave pública por site com verificação de origem; mensagens viram tickets.                                   |
| 20  | Relatórios de agência | Feito  | Marca por cliente, relatório _white-label_ com pré-visualização e impressão.                                 |

## E. Experiência

| #   | Proposta                | Estado | Notas                                                                                                      |
| --- | ----------------------- | ------ | ---------------------------------------------------------------------------------------------------------- |
| 21  | Voz                     | Feito  | Botão de microfone (até 60 s), transcrição local, revisão antes de enviar. A app pede acesso ao microfone. |
| 22  | Aprovações no telemóvel | Feito  | Ecrã "Decisões (telemóvel)" instalável como app web. O telemóvel tem de chegar ao Mac pela rede local.     |
| 23  | Linha do tempo          | Feito  | Autonomia → Linha do tempo, em português.                                                                  |
| 24  | Atualizações            | Feito  | Definições e menu da app leem o manifesto configurado. Ainda não há canal público (manifesto local).       |
| 25  | OCR                     | Feito  | Conectores → OCR: PDFs e imagens lidos pelo modelo de visão local.                                         |

## Testes

- API: testes novos (`test_kiko_autonomy`, `test_kiko_business`, `test_kiko_connectors`,
  `test_kiko_ecosystem`, `test_desktop_updates`) em SQLite e PostgreSQL; suite completa verde
  exceto a falha antiga `test_auth.py::test_refresh_reuse_revokes_family`.
- Web: typecheck, lint, 123 testes, build estático.
- Desktop: `cargo fmt`, `clippy -D warnings`, 25 testes.
- Percurso real neste Mac com a IA local (ver relatório final da 0.7.0).
