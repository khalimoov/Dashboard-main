-- Заявка GLPI привязана по номеру (завели в GLPI вручную), а не создана порталом. При «Отвязать» портал удаляет
-- в GLPI только свою заявку, с которой там ещё ничего не делали; привязанную вручную — лишь с подтверждения.
ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_linked boolean NOT NULL DEFAULT false;

UPDATE requests r SET glpi_linked = true
 WHERE r.glpi_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM history h WHERE h.request_id = r.id AND h.action = 'Привязана заявка GLPI № ' || r.glpi_id);
