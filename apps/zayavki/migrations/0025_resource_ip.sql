-- IP-адрес ПК сотрудника в «Информация, связи»: у ресурса справочника — подставлять ли его в заявку самому;
-- в заявке — адреса на момент её создания (по одному в строке), идут с новой строки после текста info.
ALTER TABLE resources ADD COLUMN IF NOT EXISTS with_ip boolean NOT NULL DEFAULT false;
ALTER TABLE request_resources ADD COLUMN IF NOT EXISTS ip text NOT NULL DEFAULT '';
