"""Начальные данные для пустой базы (из присланных образцов заявок)."""
from .services import orgs
from .text import norm

REVOKE_SIGNER = ("Группа ИТ Филиал-1", "Петров П.П.")


def seed(db):
    """Заполнить пустую базу образцами ресурсов, шаблонов и подписантов. Ничего не делает, если ресурсы уже есть.
    Пользователей не заводит: они — в портале (администратор и пароль — при первом запуске портала)."""
    if db.value("SELECT count(*) FROM resources") or db.value("SELECT count(*) FROM requests"):
        return False
    with db.tx():
        org = orgs.first(db)["id"]  # учреждение «Филиал-1» заводит миграция

        def res(name, short="", info="", perm="", parent=None, sort=0):
            return db.insert("INSERT INTO resources(org_id, parent_id, name, short, default_info, default_perm, sort) "
                             "VALUES(:o, :p, :n, :s, :i, :perm, :sort) RETURNING id",
                             o=org, p=parent, n=name, s=short, i=info, perm=perm, sort=sort)

        mail = res("Система электронной почты предприятия", "лотус", "", "Пользователь", sort=10)
        infopro = res("Система «ИНФОПРО» подсистема «Бухгалтерский учет» к/з «Бухгалтерский учет "
                      "поступления, наличия и использования материальных ценностей».", "инфопро", sort=20)
        children = [
            ("Складские документы (Sklad.exe)", "Данные по 19 площадке", "Запись"),
            ("Справочник материалов (Materials.exe)", "Все данные", "Чтение"),
            ("Складские документы (Contract.exe)", "Данные 19 площадки", "Запись"),
            ("Аналитический учет материалов и оборудования (CalcMat.exe)", "Все данные", "Чтение"),
            ("Ежемесячные остатки ТМЦ предприятия (Mts_Rest.exe)", "Все данные", "Чтение"),
            ("Справочник предприятий (Firms.exe)", "Все данные", "Чтение"),
            ("Справочник курсов валют (Measures.exe)", "Все данные", "Чтение"),
        ]
        child_ids = [res(n, "", i, p, parent=infopro, sort=k) for k, (n, i, p) in enumerate(children)]
        tmc = res("Web-модуль “Ежемесячные остатки ТМЦ по подразделениям предприятия” в Intranet портале предприятия",
                  "остатки ТМЦ", "10.0.0.30", "Чтение", sort=30)

        tid = db.insert("INSERT INTO templates(org_id, name, description, sort) VALUES(:o, :n, :d, 10) RETURNING id",
                        o=org, n="Кладовщик — ИНФОПРО, остатки ТМЦ",
                        d="Лотус (почта) + ИНФОПРО (склад) + Web-модуль остатков ТМЦ")
        items = [(mail, "", "Пользователь")] + [(cid, c[1], c[2]) for cid, c in zip(child_ids, children)]
        items.append((tmc, "10.0.0.30", "Чтение"))
        for k, (rid, info, perm) in enumerate(items):
            db.run("INSERT INTO template_items(template_id, resource_id, info, perm, sort) VALUES(:t, :r, :i, :p, :k)",
                   t=tid, r=rid, i=info, p=perm, k=k)

        for name, pos, head in [("ЦРГО", "Начальник ЦРГО", "Кузнецов К.К."),
                                ("Рудник Северный", "Начальник рудник Северный", "Николаев Н.Н.")]:
            db.run("INSERT INTO subdivisions(org_id, name, name_key, head_position, head_name) "
                   "VALUES(:o, :n, :k, :p, :h) ON CONFLICT (org_id, name_key) DO NOTHING",
                   o=org, n=name, k=norm(name), p=pos, h=head)
        for k, (pos, name) in enumerate([("Зам.начальник по безопасности рудника Северный", "Сидоров С.С."),
                                         ("Руководитель группы ИТ “Филиал-1”", "Петров П.П."),
                                         ("Инженер компьютерных систем группы ИТ “Филиал-1”", "Иванов И.И.")], 1):
            db.run("INSERT INTO approvers(org_id, position, name, is_default, sort) VALUES(:o, :p, :n, true, :s)",
                   o=org, p=pos, n=name, s=k)
        sid = db.insert("INSERT INTO approver_sets(org_id, name, is_default) VALUES(:o, 'Основной', true) RETURNING id",
                        o=org)
        db.run("INSERT INTO approver_set_items(set_id, approver_id, sort) SELECT :s, id, sort FROM approvers "
               "WHERE org_id = :o", s=sid, o=org)
        seed_settings(db)
    return True


def seed_settings(db):
    """Настройки первого учреждения, которых может не быть в базе, перенесённой из старой версии."""
    org = orgs.first(db)["id"]
    for key, value in (("revoke_head_position", REVOKE_SIGNER[0]), ("revoke_head_name", REVOKE_SIGNER[1])):
        db.run("INSERT INTO org_settings(org_id, key, value) VALUES(:o, :k, :v) ON CONFLICT (org_id, key) DO NOTHING",
               o=org, k=key, v=value)
