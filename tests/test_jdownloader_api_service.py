import unittest

from unittest.mock import patch

from backend.services import jdownloader_api_service as jd2


class JDownloaderRemovalAPITests(unittest.TestCase):

    @patch.object(jd2, "_call", return_value=True)
    def test_removal_targets_only_explicit_link_ids(self, call):
        self.assertTrue(jd2.remove_links_only([12, 34]))
        call.assert_called_once_with(
            "downloadsV2/cleanup",
            [12, 34],
            [],
            "DELETE_FINISHED",
            "REMOVE_LINKS_ONLY",
            "SELECTED",
        )

    def test_removal_rejects_invalid_or_unbounded_selections(self):
        for value in ([], [True], [0], [-1], [1, 1], list(range(1, 52))):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    jd2.remove_links_only(value)


if __name__ == "__main__":
    unittest.main()
