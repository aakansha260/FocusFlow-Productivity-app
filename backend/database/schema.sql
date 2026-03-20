-- Focus Flow canonical schema
-- Run once against the target MySQL database.

CREATE TABLE IF NOT EXISTS users (
  id INT PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(255) NULL,
  email VARCHAR(255) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NULL,
  google_id VARCHAR(255) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS password_reset_tokens (
  id INT PRIMARY KEY AUTO_INCREMENT,
  user_id INT NOT NULL,
  token_hash VARCHAR(255) NOT NULL,
  expires_at DATETIME NOT NULL,
  used_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS devices (
  id INT PRIMARY KEY AUTO_INCREMENT,
  user_id INT NOT NULL,
  name VARCHAR(255) NOT NULL,
  status VARCHAR(50) NOT NULL DEFAULT 'active',
  invite_id INT NULL,
  agent_key VARCHAR(255) NULL,
  hostname VARCHAR(255) NULL,
  platform VARCHAR(255) NULL,
  agent_version VARCHAR(255) NULL,
  timezone_offset_minutes INT NULL,
  agent_detected_at DATETIME NULL,
  last_seen_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS device_invites (
  id INT PRIMARY KEY AUTO_INCREMENT,
  user_id INT NOT NULL,
  device_name VARCHAR(255) NOT NULL,
  token_hash VARCHAR(255) NOT NULL UNIQUE,
  raw_token VARCHAR(255) NULL,
  expires_at DATETIME NOT NULL,
  opened_at DATETIME NULL,
  agent_registered_at DATETIME NULL,
  used_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS focus_sessions (
  session_id INT PRIMARY KEY AUTO_INCREMENT,
  device_id INT NOT NULL,
  start_time DATETIME NOT NULL,
  end_time DATETIME NULL,
  status VARCHAR(50) NOT NULL DEFAULT 'running',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS website_rules (
  rule_id INT PRIMARY KEY AUTO_INCREMENT,
  device_id INT NOT NULL,
  domain VARCHAR(255) NOT NULL,
  rule_type VARCHAR(16) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uniq_website_rule (device_id, domain),
  FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS website_category_rules (
  rule_id INT PRIMARY KEY AUTO_INCREMENT,
  device_id INT NOT NULL,
  category VARCHAR(255) NOT NULL,
  rule_type VARCHAR(16) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uniq_category_rule (device_id, category),
  FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS site_catalog (
  id INT PRIMARY KEY AUTO_INCREMENT,
  domain VARCHAR(255) NOT NULL,
  display_name VARCHAR(255) NULL,
  category VARCHAR(255) NULL,
  classification VARCHAR(64) NULL,
  is_productive TINYINT(1) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uniq_site_domain (domain)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS site_rules (
  id INT PRIMARY KEY AUTO_INCREMENT,
  site_id INT NOT NULL,
  rule VARCHAR(16) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uniq_site_rule (site_id),
  FOREIGN KEY (site_id) REFERENCES site_catalog(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS app_catalog (
  id INT PRIMARY KEY AUTO_INCREMENT,
  app_identifier VARCHAR(255) NOT NULL,
  display_name VARCHAR(255) NULL,
  category VARCHAR(255) NULL,
  classification VARCHAR(64) NULL,
  is_productive TINYINT(1) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uniq_app_identifier (app_identifier)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS app_usage (
  id INT PRIMARY KEY AUTO_INCREMENT,
  device_id INT NOT NULL,
  app_identifier VARCHAR(255) NULL,
  start_time DATETIME NULL,
  end_time DATETIME NULL,
  duration INT NULL,
  duration_seconds INT NULL,
  FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE,
  KEY idx_app_usage_device_id (device_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS site_usage (
  id INT PRIMARY KEY AUTO_INCREMENT,
  device_id INT NOT NULL,
  domain VARCHAR(255) NULL,
  start_time DATETIME NULL,
  end_time DATETIME NULL,
  duration INT NULL,
  duration_seconds INT NULL,
  FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE,
  KEY idx_site_usage_device_id (device_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
