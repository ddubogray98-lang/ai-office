INSERT INTO office.people (login, label, enabled) VALUES
    ('ai-first', 'Основатель 1', true),
    ('ai-second', 'Основатель 2', true);

INSERT INTO authority.staff (login, title, enabled, may_delegate, may_draft, supervisor) VALUES
    ('ai-lead', 'Ведущий аналитик', true, true, true, NULL),
    ('ai-analyst', 'Аналитик 1С', true, false, true, 'ai-lead'),
    ('ai-techlead', 'Главный архитектор', true, true, true, NULL),
    ('ai-architect', 'Архитектор решений', true, false, true, 'ai-techlead'),
    ('ai-finlead', 'Руководитель финансового отдела', true, true, true, NULL),
    ('ai-finance', 'Финансовый аналитик', true, false, true, 'ai-finlead');

INSERT INTO authority.departments (code, title, lead_login, specialist) VALUES
    ('analysis', 'Аналитика 1С', 'ai-lead', 'ai-analyst'),
    ('architecture', 'Проектирование', 'ai-techlead', 'ai-architect'),
    ('finance', 'Финансы', 'ai-finlead', 'ai-finance');

-- Use the regular append path, including audit and both founders' deliveries.
SET SESSION AUTHORIZATION "ai-first";
SELECT * FROM office.record_event(
    gen_random_uuid(), 'ai-office', 'project', 'passport', 0,
    'Зарегистрирован внутренний проект инфраструктуры Office.',
    'Автоматическое создание пустой компании при установке.',
    '{"customer":"Внутренний проект","title":"Инфраструктура компании","executor":"installer"}'::jsonb
);
RESET SESSION AUTHORIZATION;
DO $$
BEGIN
    IF (SELECT count(*) FROM office.delivery) <> 2
       OR (SELECT count(*) FROM office.events) <> 1
       OR (SELECT count(*) FROM authority.staff) <> 6
       OR (SELECT count(*) FROM authority.departments) <> 3
    THEN
        RAISE EXCEPTION 'Office bootstrap verification failed';
    END IF;
END $$;
