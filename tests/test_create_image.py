import base64
from io import BytesIO
from unittest.mock import Mock, patch

from PIL import Image

from jobs import create_image


def test_create_image(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-api-key")
    source = BytesIO()
    Image.new("RGB", (1024, 1024), "red").save(source, format="PNG")

    with patch("jobs.create_image.OpenAI") as mock_openai:
        generate = mock_openai.return_value.images.generate
        generate.return_value.data = [
            Mock(b64_json=base64.b64encode(source.getvalue()).decode("ascii"))
        ]

        result = create_image.create_image("A movie poster")

    mock_openai.assert_called_once_with(api_key="test-api-key")
    generate.assert_called_once_with(
        model="gpt-image-2.5-flare",
        prompt="A movie poster",
        n=1,
        size="1024x1024",
        quality="low",
    )
    with Image.open(BytesIO(result)) as image:
        assert image.format == "PNG"
        assert image.size == (512, 512)
        assert image.getpixel((256, 256)) == (255, 0, 0)
