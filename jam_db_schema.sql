-- Mercury JAM Mock active database schema
-- Compatible with MySQL 5.7.
--
-- This file contains structure only. Select the target database before running:
--   USE `Raunak1089$jam_db`;
--
-- Legacy migration tables are removed and not recreated because the
-- application no longer uses them.

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;

-- Drop dependent tables before their parents.
DROP TABLE IF EXISTS `exam_attempts`;
DROP TABLE IF EXISTS `test_type_question_rules`;
DROP TABLE IF EXISTS `test_type_sections`;
DROP TABLE IF EXISTS `papers`;
DROP TABLE IF EXISTS `students`;
DROP TABLE IF EXISTS `test_types`;
DROP TABLE IF EXISTS `students_backup_20260905`;
DROP TABLE IF EXISTS `candidates`;

CREATE TABLE `test_types` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `code` varchar(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  `name` varchar(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  `duration_minutes` smallint(5) unsigned NOT NULL,
  `total_questions` smallint(5) unsigned NOT NULL,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_test_types_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `students` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `full_name` varchar(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  `mobile` varchar(30) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `email` varchar(191) COLLATE utf8mb4_unicode_ci NOT NULL,
  `password` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  `email_verified_at` datetime DEFAULT NULL,
  `last_login_at` datetime DEFAULT NULL,
  `grad_year` int(11) DEFAULT NULL,
  `legacy_candidate_id` int(11) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_students_email` (`email`),
  UNIQUE KEY `uq_students_legacy` (`legacy_candidate_id`),
  KEY `idx_students_name` (`full_name`),
  KEY `idx_students_mobile` (`mobile`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `papers` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `paper_code` varchar(80) COLLATE utf8mb4_unicode_ci NOT NULL,
  `title` varchar(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  `test_type_id` int(10) unsigned NOT NULL,
  `subject_code` varchar(50) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `year_label` varchar(30) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `json_filename` varchar(191) COLLATE utf8mb4_unicode_ci NOT NULL,
  `question_count` smallint(5) unsigned NOT NULL,
  `is_available` tinyint(1) NOT NULL DEFAULT '0',
  `display_order` int(11) NOT NULL DEFAULT '0',
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_papers_code` (`paper_code`),
  UNIQUE KEY `uq_papers_filename` (`json_filename`),
  KEY `idx_papers_test_type` (`test_type_id`),
  CONSTRAINT `fk_paper_test_type`
    FOREIGN KEY (`test_type_id`) REFERENCES `test_types` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `test_type_sections` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `test_type_id` int(10) unsigned NOT NULL,
  `section_code` varchar(20) COLLATE utf8mb4_unicode_ci NOT NULL,
  `section_name` varchar(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  `start_question` smallint(5) unsigned NOT NULL,
  `end_question` smallint(5) unsigned NOT NULL,
  `display_order` smallint(5) unsigned NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_section_code` (`test_type_id`,`section_code`),
  UNIQUE KEY `uq_section_order` (`test_type_id`,`display_order`),
  CONSTRAINT `fk_section_test_type`
    FOREIGN KEY (`test_type_id`) REFERENCES `test_types` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `test_type_question_rules` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `test_type_id` int(10) unsigned NOT NULL,
  `start_question` smallint(5) unsigned NOT NULL,
  `end_question` smallint(5) unsigned NOT NULL,
  `question_type` varchar(10) COLLATE utf8mb4_unicode_ci NOT NULL,
  `correct_marks` varchar(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  `negative_marks_numerator` smallint(5) unsigned NOT NULL DEFAULT '0',
  `negative_marks_denominator` smallint(5) unsigned NOT NULL DEFAULT '1',
  `display_order` smallint(5) unsigned NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_rule_order` (`test_type_id`,`display_order`),
  CONSTRAINT `fk_rule_test_type`
    FOREIGN KEY (`test_type_id`) REFERENCES `test_types` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE `exam_attempts` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `student_id` int(10) unsigned NOT NULL,
  `paper_id` int(10) unsigned DEFAULT NULL,
  `requested_paper_code` varchar(100) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `password` varchar(20) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `status` varchar(20) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'assigned',
  `exam_responses` longtext COLLATE utf8mb4_unicode_ci,
  `config_snapshot` longtext COLLATE utf8mb4_unicode_ci,
  `score` decimal(10,3) DEFAULT NULL,
  `started_at` datetime DEFAULT NULL,
  `last_saved_at` datetime DEFAULT NULL,
  `submitted_at` datetime DEFAULT NULL,
  `legacy_candidate_id` int(11) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_attempt_legacy` (`legacy_candidate_id`),
  KEY `idx_attempt_student_created` (`student_id`,`created_at`),
  KEY `idx_attempt_paper` (`paper_id`),
  KEY `idx_attempt_status` (`status`),
  CONSTRAINT `fk_attempt_paper`
    FOREIGN KEY (`paper_id`) REFERENCES `papers` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_attempt_student`
    FOREIGN KEY (`student_id`) REFERENCES `students` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;
/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;