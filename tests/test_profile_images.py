import io
import os
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import app as chargehub


class ProfileImageTests(unittest.TestCase):
    def test_upload_is_normalized_without_writing_to_local_disk(self):
        source = io.BytesIO()
        Image.new("RGB", (16, 16), color="blue").save(source, format="PNG")
        upload = SimpleNamespace(stream=io.BytesIO(source.getvalue()))

        filename, image_data = chargehub.save_profile_image(upload)

        self.assertRegex(filename, re.compile(r"^[a-f0-9]{32}\.webp$"))
        self.assertTrue(image_data.startswith(b"RIFF"))
        self.assertFalse(
            os.path.exists(
                os.path.join(chargehub.app.config["PROFILE_UPLOAD_FOLDER"], filename)
            )
        )

    def test_profile_image_bytes_are_loaded_from_database(self):
        cursor = SimpleNamespace(
            execute=unittest.mock.Mock(),
            fetchone=lambda: {"image_data": memoryview(b"webp-data")},
            close=unittest.mock.Mock(),
        )
        connection = SimpleNamespace(cursor=lambda dictionary=False: cursor, close=unittest.mock.Mock())

        class ConnectionContext:
            def __enter__(self):
                return connection

            def __exit__(self, exc_type, exc_value, traceback):
                connection.close()

        with patch.object(chargehub, "database_connection", return_value=ConnectionContext()):
            image_data = chargehub.get_profile_image_data("a" * 32 + ".webp")

        self.assertEqual(image_data, b"webp-data")
        cursor.execute.assert_called_once_with(
            "SELECT image_data FROM profile_images WHERE filename = %s",
            ("a" * 32 + ".webp",),
        )


if __name__ == "__main__":
    unittest.main()
