-- Дополнительный LDAP-фильтр убран: учётки исключаются списком логинов и папок
DELETE FROM settings WHERE key = 'ad_filter';
