# AI Office 2.1.0 · Deployment guide for agents / Памятка агенту

Check [acceptance status](docs/TESTS.en.md) before selecting a tag. Для выбора версии проверьте [состояние приёмки](docs/TESTS.md).

## English

Use the language of the owner. A repository URL does not grant administrator access, permission to buy a VM or consent to send client information to a model. Follow the actual request. If the owner asked for an installation, complete all authorized steps and report each verifiable result.

1. **Identify the machine.** Use a dedicated x86-64 VM with systemd. Check hostname, console access, sudo, free space, OS release and existing services. Confirm a snapshot or a recoverable clean baseline. If the owner has only a laptop, ask where the VM may be provisioned. Do not silently deploy on the laptop.
2. **Choose the path.** Read [Install and update](docs/INSTALL.en.md). Use a separate root-controlled /opt/ai-office-2.1.0 directory. Review scripts and dependencies before running them. An existing /srv/ai-office/.office-ready means update or verify. A partial installation requires diagnosis. Never remove an existing cluster to make a preflight pass.
3. **Run the plan first.** A new install uses install.sh plan, then install and verify. For existing public installations follow 1.0.0 → 1.1.0 → 2.1.0. Run update.sh plan and apply separately for each step. The final step restarts both background workers within an authorized maintenance window. Do not run container-test as a production installer. Confirm no work is in flight before applying or rolling back. Preserve business data, profiles and local settings.
4. **Connect from the owner's computer.** Follow [Remote access](docs/REMOTE.en.md) and [Connection details](docs/CONNECT.en.md). Use a distinct SSH key per owner. Keep the admin console open. Do not copy credentials. Start with one owner. The other can sign in later. Use the private browser callback tunnel only while the owner signs in.
5. **Accept the installation.** Check actual service states, logs, 13 repositories per owner, 77 profiles, 72 skills, seven MCP servers, memory and the queue. Open /srv/ai-office/Компания in a remote Codex session. Verify the company passport. Test [one synthetic task](docs/WORKFLOW.en.md) only within the owner's usage authorization. Separate a client login from an actual model response and an accepted job.
6. **Hand over.** Provide the release, platform, installed paths, test evidence, rollback location and any remaining owner actions. Keep system details and logs private. Schedule backups only with the owner's chosen storage and retention. For full recovery, test an encrypted VM snapshot in isolation before production. An application rollback is not a database restore.

## Русский

Работайте на языке владельца. Ссылка не даёт прав администратора, согласия на покупку ВМ или отправку клиентских данных в модель. Если поручена установка, выполните разрешённые этапы до проверки результата.

1. **Определите узел.** Нужна отдельная ВМ x86-64 с systemd. Проверьте адрес, консоль, sudo, свободное место, ОС и действующие сервисы. До установки зафиксируйте снимок или способ вернуть чистую ВМ. Если есть только ноутбук, уточните площадку для сервера.
2. **Выберите сценарий.** Откройте [установку и обновление](docs/INSTALL.md). Поместите исходники в отдельный каталог /opt/ai-office-2.1.0 под контролем root. Проверьте код и зависимости. Если уже есть /srv/ai-office/.office-ready, нужна проверка или обновление. При следах частичной установки сначала найдите причину. Не удаляйте чужие базы или пользователей.
3. **Выполните план.** На новой ВМ используйте install.sh plan, затем install и verify. Для публичных установок идите по пути 1.0.0 → 1.1.0 → 2.1.0. На каждом шаге отдельно выполняйте update.sh plan и apply. Последний шаг перезапускает обе фоновые службы в согласованное окно. Не используйте container-test для рабочей установки. До применения или отката проверьте очередь и отсутствие активных заданий. Сохраняйте документы, профили и настройки владельцев.
4. **Помогите подключиться с ноутбука.** Используйте [удалённый доступ](docs/REMOTE.md) и [подробную настройку](docs/CONNECT.md). Каждому владельцу нужен отдельный ключ. Оставьте административную консоль открытой до проверки входа. Для начала достаточно первого владельца. Вход в ChatGPT он подтверждает лично. Временный туннель нужен только на время входа через браузер.
5. **Проверьте результат.** Сверьте службы и журналы, 13 репозиториев у каждого владельца, 77 профилей, 72 навыка, семь MCP, память и очередь. Откройте /srv/ai-office/Компания в удалённом чате Codex. Поднимите паспорт компании. С согласия на расход лимита пройдите [учебное поручение](docs/WORKFLOW.md). Отдельно отметьте личный вход, ответ модели и принятие задания.
6. **Передайте рабочее место.** Укажите версию, платформу, пути, подтверждённые проверки, местоположение копий и действия владельца. Не публикуйте журналы. Площадку и срок хранения резервных копий определяет владелец. До эксплуатации проверьте восстановление защищённого снимка ВМ в изоляции. Откат приложения не восстанавливает базу.

## 2.1 · Project flows / Управление проектами

Read [Flow setup](docs/FLOWS.en.md) or [Инструкция](docs/FLOWS.md) before registering a project. Verify the offline demo first. Keep scheduling opt-in. Confirm a main-memory passport before dispatch. Exclude credentials and real customer data from examples.
