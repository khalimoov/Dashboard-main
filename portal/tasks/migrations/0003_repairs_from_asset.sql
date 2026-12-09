-- Журнал ремонтов «Учёта ИТ» (asset.repair) — в «TO DO» (tasks.repairs): ремонты дальше ведутся только из заявок,
-- «Учёт ИТ» получает статус записи «В ремонте» / «В эксплуатации» / «Списано» и строку её истории (tasks/host.py).
-- Повтор не дублирует (legacy_id = asset.repair.id). Мастер — пользователь портала через asset.staff.core_user_id,
-- учреждение — через core.orgs.asset_org_id. Заявки у старых ремонтов нет. «Учёта» ещё нет (новая установка) — пропуск.
DO $$
BEGIN
  IF to_regclass('asset.repair') IS NULL OR to_regclass('asset.staff') IS NULL THEN
    RETURN;
  END IF;
  EXECUTE $q$
    INSERT INTO tasks.repairs (org_id, item_id, inv, type_name, master_id, master_name, from_date, to_date,
                               result, note, done_note, legacy_id)
    SELECT coalesce(o.id, (SELECT id FROM core.orgs ORDER BY sort, id LIMIT 1)),
           r.item_id, r.inv, r.type_name, s.core_user_id, r.master_name,
           coalesce(r.from_date, r.to_date, current_date),
           CASE WHEN r.to_date IS NOT NULL THEN greatest(r.to_date, coalesce(r.from_date, r.to_date)) END,
           r.result, r.note, r.done_note, r.id
    FROM asset.repair r
    LEFT JOIN core.orgs o ON o.asset_org_id = r.org_id
    LEFT JOIN asset.staff s ON s.id = r.master_id
    WHERE EXISTS (SELECT 1 FROM core.orgs)
    ORDER BY r.to_date IS NULL, r.from_date DESC NULLS LAST
    ON CONFLICT DO NOTHING
  $q$;
END $$;
