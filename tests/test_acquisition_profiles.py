import unittest

from core.acquisition.profiles import (
    FULL_LOGICAL_STAGES,
    QUICK_STAGES,
    STANDARD_STAGES,
    STAGE_ORDER,
    UnknownAcquisitionProfileError,
    UnknownAcquisitionStageError,
    resolve_stages,
)


class AcquisitionProfileTests(unittest.TestCase):
    def test_quick_profile_resolves_expected_stages_in_pipeline_order(self) -> None:
        stages = resolve_stages("quick")
        self.assertEqual([stage.name for stage in stages], [name for name in STAGE_ORDER if name in QUICK_STAGES])

    def test_standard_profile_resolves_expected_stages(self) -> None:
        stages = resolve_stages("standard")
        self.assertEqual([stage.name for stage in stages], [name for name in STAGE_ORDER if name in STANDARD_STAGES])

    def test_full_logical_profile_matches_original_fifteen_stage_pipeline(self) -> None:
        stages = resolve_stages("full_logical")
        self.assertEqual([stage.name for stage in stages], list(FULL_LOGICAL_STAGES))
        by_name = {stage.name: stage for stage in stages}
        self.assertEqual((by_name["whatsapp_media"].start_percent, by_name["whatsapp_media"].end_percent), (90, 91))
        self.assertEqual((by_name["telegram_media"].start_percent, by_name["telegram_media"].end_percent), (91, 92))
        self.assertEqual((by_name["signal_media"].start_percent, by_name["signal_media"].end_percent), (92, 93))
        self.assertEqual((by_name["messenger_media"].start_percent, by_name["messenger_media"].end_percent), (93, 94))
        self.assertEqual((by_name["instagram_media"].start_percent, by_name["instagram_media"].end_percent), (94, 95))
        self.assertEqual((by_name["browser_artifacts"].start_percent, by_name["browser_artifacts"].end_percent), (95, 97))
        self.assertEqual((by_name["system_artifacts"].start_percent, by_name["system_artifacts"].end_percent), (97, 98))
        self.assertEqual((by_name["file_system_inventory"].start_percent, by_name["file_system_inventory"].end_percent), (98, 100))

    def test_default_profile_is_full_logical(self) -> None:
        self.assertEqual([stage.name for stage in resolve_stages()], list(FULL_LOGICAL_STAGES))

    def test_custom_profile_resolves_requested_stages_in_pipeline_order(self) -> None:
        stages = resolve_stages("custom", custom_stages=["file_system_inventory", "device_information"])
        # Order is normalized to the canonical pipeline order regardless
        # of the order stages were requested in.
        self.assertEqual([stage.name for stage in stages], ["device_information", "file_system_inventory"])

    def test_custom_profile_without_stages_raises(self) -> None:
        with self.assertRaises(ValueError):
            resolve_stages("custom", custom_stages=None)

    def test_custom_profile_with_unknown_stage_raises(self) -> None:
        with self.assertRaises(UnknownAcquisitionStageError):
            resolve_stages("custom", custom_stages=["not_a_real_stage"])

    def test_unknown_profile_name_raises(self) -> None:
        with self.assertRaises(UnknownAcquisitionProfileError):
            resolve_stages("does_not_exist")


if __name__ == "__main__":
    unittest.main()
