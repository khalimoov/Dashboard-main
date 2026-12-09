-- Права пользователя портала по учреждениям — одни на все разделы («Заявки ИТ», «Учёт ИТ», «TO DO»):
-- view — только смотреть, work — работать (по своей роли в разделе). Учреждения нет в списке — оно не видно.
-- Администратору портала открыты все учреждения (sso.org_access), строки ему не нужны.
-- users.org_id остаётся основным учреждением: с него человек начинает работу.
CREATE TABLE IF NOT EXISTS user_orgs (
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id  bigint NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
    level   text   NOT NULL CHECK (level IN ('view', 'work')),
    PRIMARY KEY (user_id, org_id)
);

-- своё учреждение — работать, как и было
INSERT INTO user_orgs(user_id, org_id, level)
SELECT id, org_id, 'work' FROM users WHERE org_id IS NOT NULL AND deleted_at IS NULL
ON CONFLICT DO NOTHING;
