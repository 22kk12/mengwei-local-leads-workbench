ALTER TABLE social_accounts
ADD COLUMN persona_config JSON DEFAULT '{"role_identity":"","speaking_tone":"","visual_style":"default","catchphrase":"","industry_type":"","target_audience":"","store_features":""}';

UPDATE social_accounts
SET persona_config = '{"role_identity":"","speaking_tone":"","visual_style":"default","catchphrase":"","industry_type":"","target_audience":"","store_features":""}'
WHERE persona_config IS NULL;

CREATE TABLE IF NOT EXISTS account_poi_locks (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    poi_asset_id INTEGER NOT NULL,
    expire_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT fk_account_poi_locks_account_id_social_accounts
        FOREIGN KEY (account_id) REFERENCES social_accounts (id) ON DELETE CASCADE,
    CONSTRAINT fk_account_poi_locks_poi_asset_id_local_poi_assets
        FOREIGN KEY (poi_asset_id) REFERENCES local_poi_assets (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_account_poi_locks_account_id ON account_poi_locks (account_id);
CREATE INDEX IF NOT EXISTS ix_account_poi_locks_poi_asset_id ON account_poi_locks (poi_asset_id);
CREATE INDEX IF NOT EXISTS ix_account_poi_locks_expire_at ON account_poi_locks (expire_at);
