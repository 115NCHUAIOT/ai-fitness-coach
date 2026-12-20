import unittest
from unittest.mock import patch

from utils.nltk_resources import ensure_nltk_resource


class NltkResourcesTests(unittest.TestCase):
    @patch("utils.nltk_resources.nltk.download")
    @patch("utils.nltk_resources.nltk.data.find")
    def test_present_resource_does_not_download(self, find, download):
        find.return_value = "/local/nltk/punkt_tab"
        ensure_nltk_resource("punkt_tab", "tokenizers/punkt_tab", offline=True)
        download.assert_not_called()

    @patch("utils.nltk_resources.nltk.download")
    @patch("utils.nltk_resources.nltk.data.find", side_effect=LookupError)
    def test_offline_missing_resource_fails_without_download(self, find, download):
        with self.assertRaisesRegex(RuntimeError, "punkt_tab"):
            ensure_nltk_resource("punkt_tab", "tokenizers/punkt_tab", offline=True)
        download.assert_not_called()

    @patch("utils.nltk_resources.nltk.download", return_value=True)
    @patch("utils.nltk_resources.nltk.data.find", side_effect=LookupError)
    def test_online_missing_resource_downloads(self, find, download):
        ensure_nltk_resource("punkt_tab", "tokenizers/punkt_tab", offline=False)
        download.assert_called_once_with("punkt_tab")

    @patch("utils.nltk_resources.nltk.download", return_value=False)
    @patch("utils.nltk_resources.nltk.data.find", side_effect=LookupError)
    def test_failed_download_raises(self, find, download):
        with self.assertRaisesRegex(RuntimeError, "Could not download"):
            ensure_nltk_resource("punkt_tab", "tokenizers/punkt_tab", offline=False)


if __name__ == "__main__":
    unittest.main()
