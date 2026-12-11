import json
import logging
import random
import re
import unicodedata

from googletrans import LANGUAGES

from jobs import BASE


logger = logging.getLogger(__name__)

# Curated pool of intermediary languages for translation chains.
# Low-resource and typologically distant languages distort meaning far more
# than high-resource European languages, which modern neural translation
# round-trips almost verbatim.
LOSSY_LANGUAGES = sorted(set([
	"am", "ceb", "co", "eo", "eu", "gd", "ha", "haw", "hmn", "ht",
	"ig", "ja", "jw", "ka", "kk", "km", "ku", "ky", "la", "lb",
	"lo", "mi", "mn", "mt", "my", "ne", "ny", "pa", "si", "sm",
	"sn", "so", "st", "su", "tg", "th", "xh", "yo", "zu",
]) & set(LANGUAGES))


def generate_language_chain(k, source_language, target_language):
	"""Generate a language chain for translation.
	 
	Randomizes a list of k+2 language codes with the specified
	initial and last languages. Intermediary languages are sampled
	without replacement from a curated pool of low-resource and
	typologically distant languages to maximize translation drift.

	Args:
		k (int): the number of intermediary languages to use
		source_language (str): the source language code, e.g. "en"
		target_language (str): the target language code, e.g. "fr"
	Return:
		A list of language codes to use for translation in order.
	"""
	# Ensure none of the intermediary languages are the same as source or target language
	available_languages = [
		code for code in LOSSY_LANGUAGES
		if code not in (source_language, target_language)
	]
	languages = random.sample(available_languages, min(k, len(available_languages)))
	return [source_language] + languages + [target_language]

def split_sentences(text):
	"""Split a block of text into individual sentences.

	Translating sentences in isolation denies the translator surrounding
	context, making mistranslations considerably more likely.
	"""
	return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]

def degrade_text(s):
	"""Lossily degrade text before a translation hop to encourage mistranslation:
	 * lowercase, so proper names look like regular words
	 * strip diacritics from Latin characters, altering words in many languages
	"""
	s = s.lower()
	# Drop combining marks, but only those attached to ASCII base characters;
	# in scripts like Thai the combining marks are essential vowels.
	chars = []
	previous_is_ascii_letter = False
	for char in unicodedata.normalize("NFD", s):
		if unicodedata.combining(char):
			if previous_is_ascii_letter:
				continue
		else:
			previous_is_ascii_letter = char.isascii() and char.isalpha()
		chars.append(char)
	return unicodedata.normalize("NFC", "".join(chars))

def dict_to_newline_string(dict_):
	"""Convert a dictionary to a newline delimited key:value string.
	Only flat dictionaries are supported.
	 
	For instance
		dict_to_newline_string({
			key1: value1,
			key2: value2
		})
		
		```
		key1:value1
		
		key2:value2
		```
	"""
	return "\n\n".join([f"{key}:{value}" for key,value in dict_.items()])

def newline_string_to_dict(text):
	"""Parse a newline delimited key: value string as dict.

	Inverse of dict_to_newline_string; used to map translated
	infobox content back to a dict.
	"""
	data = {}
	items = text.split("\n\n")
	
	for line in items:
		# The key, value separator may have been removed in the translation
		if ":" not in line:
			logger.warning("Can't parse '%s' as key: value, ignoring...", line)
			continue
			
		tokens = line.split(":")
		data[tokens[0]] = tokens[1].strip()

	return data

def format_as_html(article_data):
	"""Convert various sections parsed from an article as html.
	
	Args:
		article_data (dict): article content represented as a dict.
	Return:
		A dict with the same keys as the input but with the content formatted as html.
	"""
	## Movie article:
	# Wrap plot paragraphs in <p> tags
	plot = "".join([ f"<p>{p}</p>" for p in article_data["content"].get("plot", "").split("\n\n") if p ])

	# Wrap cast items in <li> tags
	cast_items = [ f"<li>{p}</li>" for p in article_data["content"].get("cast", "").split("\n") if p ]
	cast = "<ul>" + "".join(cast_items) + "</ul>"

	## Person article:
	# Wrap description  paragraphs in <p> tags
	description = "".join([ f"<p>{p}</p>" for p in article_data["content"].get("description", "").split("\n\n") if p ])

	article_data["content"].update({
		"plot": plot,
		"cast": cast,
		"description": description
	})

	return article_data

def cleanup_source_text(text, replace_newlines=True):
	"""Cleanup various whitespace and meta tokens from parsed html
	document source text.
	text.

	The source text may contain various whitespace characters and
	ref tokens like [1], [2] etc.

	Args:
		text (str): the text to clean up
		replace_newlines (bool): whether to replace newlines with whitespace
	Return:
		The cleaned up text
	"""
	replace_map = str.maketrans({
		"\u200b": "", # zero-width space
		"\xa0": "" # non-breaking space
	})
	text = text.translate(replace_map) 

	if replace_newlines:
		text = text.replace("\n", "")

	# remove consecutive whitespace characters
	text = re.sub("[ \\t]{2,}", " ", text)

	# strip ref tokens
	text = re.sub("(\[.*?\])", "", text)
	
	return text.strip()

def cleanup_translation(s):
	"""Cleanup common erroneous characters introduced by translation:
	 * extra whitespace in dollar amounts $ 300 => $300
	 * missing whitespace between sentence boundaries
	"""
	s = s.replace("$ ", "$")
	# Add whitespace if next character is uppercase
	s = re.sub(r"([a-z])(\.)([A-Z])", r"\g<1>. \g<3>", s)
	return s

def select_weighted_list_of_movie_names(batch_size):
	"""Generate a random list of movie names based on source data files.
	
	Weights from data/weight_config.json are used to determine the
	likelihood of a movie name being selected from each source file.

	The weights are relative to each other with higher value corresponding to the likelihood of that
	file being used more often.

	Args:
		batch_size (int): the number of movie names to select
	Return:
		A list of selected movie names
	"""
	with open(BASE / "data" / "weight_config.json") as f:
		weight_config = json.load(f)

	if any(weight < 0 for weight in weight_config.values()):
		raise ValueError("Movie list weights must not be negative")

	source_lists = {}
	for file, weight in weight_config.items():
		if weight == 0:
			continue
		with open(BASE / "data" / file) as f:
			source_lists[file] = list(dict.fromkeys(
				row.strip() for row in f if row.strip() and not row.lstrip().startswith("#")
			))

	unique_titles = set().union(*source_lists.values())
	if batch_size > len(unique_titles):
		raise ValueError(f"Requested {batch_size} movies, but only {len(unique_titles)} unique titles are available")

	selected = []
	for _ in range(batch_size):
		available_files = [file for file, titles in source_lists.items() if titles]
		file = random.choices(available_files, weights=[weight_config[name] for name in available_files], k=1)[0]
		title = random.choice(source_lists[file])
		selected.append(title)
		for titles in source_lists.values():
			if title in titles:
				titles.remove(title)

	return selected

def is_mostly_ascii(text, threshold=0.9):
	"""Check if the text is mostly ascii characters."""
	ascii_count = sum(1 for c in text if 32 <= ord(c) <= 126)
	return ascii_count / len(text) > threshold

def convert_article_data_schema(article_data):
	"""
	Convert old movie data format (dict) to new schema format.

	Can be removed once all old format GCS data files have expired.
	"""

	# Do nothing if already in new format
	if "content" in article_data:
		return article_data

	return {
		"title": article_data.get("metadata", {}).get("title"),
		"content": {
			"plot": article_data.get("plot", ""),
			"cast": article_data.get("cast", ""),
			"description": article_data.get("description", "")
		},
		"infobox": article_data.get("infobox", {}),
		"metadata": article_data.get("metadata", {}),
		"img": {
			"prompt": "",
			"url": article_data.get("img")
		}
	}