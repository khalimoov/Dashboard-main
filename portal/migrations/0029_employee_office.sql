-- Место работы (кабинет, пост — как «Кабинет» в AD, physicalDeliveryOfficeName) у сотрудника без AD: спрашивается при
-- добавлении в «Сотрудниках учреждений»; «Athena» подбирает по нему «Место» из справочника (как при загрузке из AD).
ALTER TABLE employees ADD COLUMN IF NOT EXISTS office text NOT NULL DEFAULT '';
