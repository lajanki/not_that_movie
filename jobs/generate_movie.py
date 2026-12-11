from difflib import SequenceMatcher
import logging
from datetime import date

from googletrans import Translator, LANGUAGES

from jobs import (
	ENV,
	create_image as image_utils,
	env_config,
	preview as preview_utils,
	utils,
	document_extract,
	gcs_utils
)
from jobs.models import ArticleData


logger = logging.getLogger(__name__)
translator = Translator()

create_image = env_config.create_image_[ENV]


BASE_URL = "https://en.wikipedia.org/api/rest_v1/page/html"

async def batch_translate_and_upload(
	batch_size: int, k: int = 2, preview: bool = False, moderate: bool = False,
) -> None:
	"""Translate a random sample of titles and store results to
	Cloud Storage bucket.
	Args:
		batch_size (int): number of translations to generate
		k (int): number of intermediary languages to use
		preview (bool): save locally instead of uploading
		moderate (bool): record image prompt moderation results
	"""
	titles = utils.select_weighted_list_of_movie_names(batch_size)
	for url_title in titles:
		logger.info("##%s", url_title)
		logger.info("%s/%s", BASE_URL, url_title)

		soup = document_extract.make_soup(url_title)
		if not soup.select("#Plot"):
			logger.error("https://en.wikipedia.org/wiki/%s doesn't apper to be a valid movie article.", url_title)
			continue

		title = document_extract.format_title(url_title)
			
		# Generate and upload a poster image
		prompt = (
			"Create an original illustrated poster for an imaginary movie. "
			"Use one or two playful, indirect visual clues inspired by the words or themes "
			f"in this title: {title}\n"
			"Invent a new composition and setting. Do not reproduce an existing poster, "
			"recognizable characters, real people, logos, or distinctive franchise imagery. "
			"Keep the imagery non-graphic and suitable for a general audience. "
			"Do not include text."
		)
		logger.info("Image prompt: %s", prompt)
		if moderate:
			image_utils.save_prompt_moderation(prompt)
		day = date.today().isoformat()
		path = f"movies/{day}/{title}"
		if preview:
			directory = preview_utils.preview_directory("movies", day, title)
			image_path = directory / "image.png"
			image_path.write_bytes(image_utils.get_template_image(prompt))
			image_url = image_path.as_uri()
		else:
			img_blob = gcs_utils.upload(
				create_image(prompt),
				f"{path}/image.png",
				content_type="image/png"
			)
			image_url = img_blob.public_url
		
		# Create an ArticleData object for the translation
		plot = document_extract.get_plot(soup)
		article_data = ArticleData(
			title=title,
			content={
				"plot": plot,
				"cast": document_extract.get_cast(soup)
			},
			infobox=document_extract.get_movie_infobox(soup),
			metadata={
				"original_title": title,
				"url_title": url_title
			},
			img={
				"url": image_url
			}
		)

		chains = {}
		result = await generate_translation(article_data, k, chains=chains if preview else None)

		# Compare at most the first 1500 characters of each plot.
		s1 = plot[:1500]
		s2 = result.content["plot"][:1500]
		res = SequenceMatcher(None, s1, s2).ratio()

		# Reject the result if the output does not seem English
		accepted = utils.is_mostly_ascii(result.content["plot"])
		if preview:
			preview_utils.save_preview(directory, article_data, result, chains, accepted, plot_similarity=res)
		if not accepted:
			logger.warning("Rejected translation: output does not appear to be English.")
			logger.info("Translated plot:\n%s", result.content["plot"])
			continue

		logger.debug("Original plot preface:\n%s", s1)
		logger.debug("Translated plot preface:\n%s", s2)

		logger.info("Plot similarity score: %.2f", res)

		if not preview:
			gcs_utils.upload(result.model_dump_json(), f"{path}/description.json")

async def generate_translation(
	article_data: ArticleData, k: int, target_language: str = "en",
	chains: dict[str, list[str]] | None = None,
) -> ArticleData:
	"""Translate a Wikipedia movie article.

	To encourage genuinely broken "telephone game" translations:
	 * each section gets its own randomized chain of lossy intermediary languages
	 * each line is translated separately, with its sentences isolated from
	   each other so the translator cannot use surrounding context
	 * text is lightly degraded (casing, diacritics) before every hop

	Args:
		article_data (ArticleData): The article data to translate
		k (int): number of intermediary languages to translate to
		target_language (str): language code for the final output language
		chains (dict | None): optional mapping to record each section's language chain
	Return:
		The translated article data as an ArticleData object
	"""
	translated_sections = {}

	# Gather all sections to translate in a single flat dict for easier processing
	sections_to_translate = {
		"title": article_data.title,
		"infobox": utils.dict_to_newline_string(article_data.infobox),
	}
	sections_to_translate.update(article_data.content)

	for idx, section in enumerate(sections_to_translate):
		# Use a fresh language chain per section for more variety
		chain = utils.generate_language_chain(k, source_language="en", target_language=target_language)
		if chains is not None:
			chains[section] = chain
		language_names = " => ".join([LANGUAGES[code] for code in chain])
		logger.info(
			"Translating %s (%d of %d) via %s",
			section, idx+1, len(sections_to_translate), language_names
		)

		text = sections_to_translate[section]
		if len(text) > 5000:
			logger.info("%s length=%d, truncating to 5000 characters", section, len(text))
			text = text[:5000]

		# Translate line by line to preserve newline based structure
		# of the cast and infobox sections.
		lines = []
		for line in text.split("\n"):
			if not line.strip():
				lines.append(line)
				continue
			lines.append(await _translate_line(line, chain))
		text = "\n".join(lines)

		text = utils.cleanup_translation(text)
		translated_sections[section] = text
	
	# Build a new ArticleData object with the translated content;
	# parse infobox back to dict and keep non-content fields unchanged.
	translated = ArticleData(
		title=translated_sections["title"],
		content={key: translated_sections[key] for key in article_data.content},
		infobox=utils.newline_string_to_dict(translated_sections["infobox"]),
		metadata=article_data.metadata,
		img=article_data.img
	)

	return translated

async def _translate_line(line: str, chain: list[str]) -> str:
	"""Translate a single line of text through a language chain.

	The line is split into sentences separated by newlines so the translator
	treats each sentence as an isolated segment without context from its
	neighbours. The text is degraded before each hop to further encourage
	mistranslation; a single API call per hop is kept to limit rate issues.
	Args:
		line (str): a single line of text (no newlines)
		chain (list): language codes to translate through in order
	Return:
		The translated line with sentence separators collapsed back to spaces.
	"""
	text = "\n".join([utils.degrade_text(s) for s in utils.split_sentences(line)])
	if not text.strip():
		return line

	for previous, current in zip(chain, chain[1:]):
		translated = await translator.translate(text, src=previous, dest=current)
		text = translated.text
		# Degrade each sentence segment again before the next hop
		if current != chain[-1]:
			text = "\n".join([
				utils.degrade_text(s) for s in text.split("\n") if s.strip()
			])

	# Reassemble the line: capitalize each output sentence and
	# collapse the internal separators back to spaces.
	sentences = [s.strip() for s in text.split("\n") if s.strip()]
	sentences = [s[0].upper() + s[1:] for s in sentences]
	return " ".join(sentences)
