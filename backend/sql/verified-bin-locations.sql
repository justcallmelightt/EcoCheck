-- 준비된 스키마. 운영 DB에는 사용자 승인 전 실행하지 않는다.
-- 기존 v2 테이블의 원본 행은 그대로 둔다. 이 파일은 빈 v3 구조만 추가한다.
USE ecocheck;

CREATE TABLE IF NOT EXISTS ecocheck_v3_location_candidates (
    candidate_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    bin_id VARCHAR(100) NOT NULL,
    latitude DOUBLE NOT NULL,
    longitude DOUBLE NOT NULL,
    coordinate_kind ENUM('actual_bin_location','bus_stop_proxy','subway_exit_proxy','building_entrance_proxy') NOT NULL,
    source_dataset VARCHAR(160) NOT NULL,
    source_snapshot VARCHAR(32) NOT NULL,
    source_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_record_id VARCHAR(160) NOT NULL,
    match_method VARCHAR(100) NOT NULL,
    evidence JSON NOT NULL,
    review_status ENUM('pending','rejected','approved') NOT NULL DEFAULT 'pending',
    reviewed_by VARCHAR(100) NULL,
    reviewed_at TIMESTAMP(3) NULL,
    review_note TEXT NULL,
    created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT fk_v3_candidate_bin FOREIGN KEY (bin_id) REFERENCES ecocheck_v2_bins(id),
    CONSTRAINT chk_v3_candidate_point CHECK (latitude BETWEEN 37 AND 38 AND longitude BETWEEN 126 AND 128),
    CONSTRAINT chk_v3_candidate_review CHECK (
        (review_status = 'pending' AND reviewed_by IS NULL AND reviewed_at IS NULL)
        OR (review_status <> 'pending' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)),
    INDEX idx_v3_candidate_bin_status (bin_id, review_status)
);

-- 승인된 좌표 버전은 INSERT만 한다. 과거 버전을 지우거나 덮어쓰지 않는다.
CREATE TABLE IF NOT EXISTS ecocheck_v3_bin_location_versions (
    version_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    bin_id VARCHAR(100) NOT NULL,
    candidate_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    latitude DOUBLE NOT NULL,
    longitude DOUBLE NOT NULL,
    coordinate_kind ENUM('actual_bin_location','bus_stop_proxy','subway_exit_proxy','building_entrance_proxy') NOT NULL,
    source_dataset VARCHAR(160) NOT NULL,
    source_snapshot VARCHAR(32) NOT NULL,
    source_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_record_id VARCHAR(160) NOT NULL,
    match_method VARCHAR(100) NOT NULL,
    approved_by VARCHAR(100) NOT NULL,
    approved_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT fk_v3_version_bin FOREIGN KEY (bin_id) REFERENCES ecocheck_v2_bins(id),
    CONSTRAINT fk_v3_version_candidate FOREIGN KEY (candidate_id) REFERENCES ecocheck_v3_location_candidates(candidate_id),
    CONSTRAINT chk_v3_version_point CHECK (latitude BETWEEN 37 AND 38 AND longitude BETWEEN 126 AND 128),
    UNIQUE KEY uq_v3_version_candidate (candidate_id),
    UNIQUE KEY uq_v3_version_bin (version_id, bin_id),
    INDEX idx_v3_version_bin (bin_id, version_id)
);

-- 이 포인터가 사용자에게 노출되는 버전이다. 후보·과거 버전은 조회되지 않는다.
CREATE TABLE IF NOT EXISTS ecocheck_v3_active_bin_locations (
    bin_id VARCHAR(100) PRIMARY KEY,
    version_id BIGINT UNSIGNED NOT NULL,
    activated_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT fk_v3_active_version FOREIGN KEY (version_id, bin_id)
        REFERENCES ecocheck_v3_bin_location_versions(version_id, bin_id)
);

CREATE TABLE IF NOT EXISTS ecocheck_v3_activation_events (
    event_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    bin_id VARCHAR(100) NOT NULL,
    previous_version_id BIGINT UNSIGNED NULL,
    new_version_id BIGINT UNSIGNED NULL,
    action ENUM('activate','switch','deactivate') NOT NULL,
    changed_by VARCHAR(100) NOT NULL,
    reason TEXT NOT NULL,
    changed_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    CONSTRAINT fk_v3_event_bin FOREIGN KEY (bin_id) REFERENCES ecocheck_v2_bins(id),
    CONSTRAINT fk_v3_event_new FOREIGN KEY (new_version_id, bin_id)
        REFERENCES ecocheck_v3_bin_location_versions(version_id, bin_id),
    INDEX idx_v3_event_bin_time (bin_id, changed_at)
);

CREATE OR REPLACE VIEW ecocheck_v3_verified_bins AS
SELECT b.id, b.district, b.address, b.detail, b.location_type, b.waste_type,
       v.latitude, v.longitude, b.source_date, v.coordinate_kind, v.source_snapshot,
       CONCAT(v.source_dataset, '; ', v.coordinate_kind, '; ', v.source_snapshot) AS source
FROM ecocheck_v2_bins AS b
JOIN ecocheck_v3_active_bin_locations AS active ON active.bin_id = b.id
JOIN ecocheck_v3_bin_location_versions AS v
  ON v.version_id = active.version_id AND v.bin_id = active.bin_id;

-- 승인된 후보의 값만 서비스 버전으로 복사할 수 있다. 서비스 버전은 수정/삭제 불가.
DROP TRIGGER IF EXISTS ecocheck_v3_version_insert_guard;
DROP TRIGGER IF EXISTS ecocheck_v3_version_update_guard;
DROP TRIGGER IF EXISTS ecocheck_v3_version_delete_guard;
DROP TRIGGER IF EXISTS ecocheck_v3_active_insert_event;
DROP TRIGGER IF EXISTS ecocheck_v3_active_update_event;
DROP TRIGGER IF EXISTS ecocheck_v3_active_delete_event;
DELIMITER $$
CREATE TRIGGER ecocheck_v3_version_insert_guard BEFORE INSERT ON ecocheck_v3_bin_location_versions
FOR EACH ROW BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM ecocheck_v3_location_candidates AS c
        WHERE c.candidate_id = NEW.candidate_id AND c.bin_id = NEW.bin_id
          AND c.review_status = 'approved' AND c.reviewed_by = NEW.approved_by
          AND c.latitude = NEW.latitude AND c.longitude = NEW.longitude
          AND c.coordinate_kind = NEW.coordinate_kind
          AND c.source_dataset = NEW.source_dataset AND c.source_snapshot = NEW.source_snapshot
          AND c.source_sha256 = NEW.source_sha256 AND c.source_record_id = NEW.source_record_id
          AND c.match_method = NEW.match_method
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Approved candidate and version must match';
    END IF;
END$$
CREATE TRIGGER ecocheck_v3_version_update_guard BEFORE UPDATE ON ecocheck_v3_bin_location_versions
FOR EACH ROW BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Location versions are immutable';
END$$
CREATE TRIGGER ecocheck_v3_version_delete_guard BEFORE DELETE ON ecocheck_v3_bin_location_versions
FOR EACH ROW BEGIN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Location versions are immutable';
END$$
CREATE TRIGGER ecocheck_v3_active_insert_event AFTER INSERT ON ecocheck_v3_active_bin_locations
FOR EACH ROW BEGIN
    INSERT INTO ecocheck_v3_activation_events
        (bin_id, previous_version_id, new_version_id, action, changed_by, reason)
    VALUES (NEW.bin_id, NULL, NEW.version_id, 'activate', LEFT(USER(),100),
            COALESCE(NULLIF(@ecocheck_change_reason,''),'reason not supplied'));
END$$
CREATE TRIGGER ecocheck_v3_active_update_event AFTER UPDATE ON ecocheck_v3_active_bin_locations
FOR EACH ROW BEGIN
    IF OLD.version_id <> NEW.version_id THEN
        INSERT INTO ecocheck_v3_activation_events
            (bin_id, previous_version_id, new_version_id, action, changed_by, reason)
        VALUES (NEW.bin_id, OLD.version_id, NEW.version_id, 'switch', LEFT(USER(),100),
                COALESCE(NULLIF(@ecocheck_change_reason,''),'reason not supplied'));
    END IF;
END$$
CREATE TRIGGER ecocheck_v3_active_delete_event AFTER DELETE ON ecocheck_v3_active_bin_locations
FOR EACH ROW BEGIN
    INSERT INTO ecocheck_v3_activation_events
        (bin_id, previous_version_id, new_version_id, action, changed_by, reason)
    VALUES (OLD.bin_id, OLD.version_id, NULL, 'deactivate', LEFT(USER(),100),
            COALESCE(NULLIF(@ecocheck_change_reason,''),'reason not supplied'));
END$$
DELIMITER ;
