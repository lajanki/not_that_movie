import base64
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from openai import OpenAI, OpenAIError
from PIL import Image

from jobs import BASE


logger = logging.getLogger(__name__)
MODERATION_RESULTS_FILE = Path("temp") / f"moderation_results_{uuid4().hex}.jsonl"

def create_image(prompt):
	"""Generate an image using OpenAI image model."""
	api_key = os.environ["OPENAI_API_KEY"]
	client = OpenAI(api_key=api_key)

	img = client.images.generate(
		model="gpt-image-2.5-flare",
		prompt=prompt,
		n=1,
		size="1024x1024",
		quality="low",
	)
	image_bytes = base64.b64decode(img.data[0].b64_json)

	# Resize the image to 512x512 using PIL
	fp = BytesIO(image_bytes)
	image = Image.open(fp)
	image = image.resize((512, 512), Image.LANCZOS)

	fp = BytesIO()
	image.save(fp, format="PNG")

	fp.seek(0)
	return fp.getvalue()

def get_template_image(prompt):
	"""Get template image content."""

	# Save prompt moderation for evaluation.
	# Use to evaluate if the prompt is safe before generating an image.
	# Note: this requires the OPENAI_API_KEY environment variable to be set.
	#save_prompt_moderation(prompt)
	logger.warning("Using default poster image")
	with open(BASE / "img" / "default_poster.png", "rb") as f:
		return f.read()

def save_prompt_moderation(prompt):
	"""Moderate a prompt and save the result for evaluation."""
	api_key = os.environ["OPENAI_API_KEY"]
	client = OpenAI(api_key=api_key)

	try:
		moderation = client.moderations.create(
			model="omni-moderation-latest",
			input=prompt,
		)
		MODERATION_RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
		with MODERATION_RESULTS_FILE.open("a", encoding="utf-8") as f:
			json.dump({"result": moderation.results[0].model_dump(mode="json")}, f)
			f.write("\n")
	except OpenAIError:
		logger.warning("Image prompt moderation failed", exc_info=True)
