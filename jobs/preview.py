import json
import logging
import textwrap
from pathlib import Path

from jobs import BASE
from jobs.models import ArticleData


logger = logging.getLogger(__name__)
PREVIEW_ROOT = BASE.parent / "temp"


def preview_directory(content_type: str, day: str, title: str) -> Path:
	root = PREVIEW_ROOT.resolve()
	directory = (root / content_type / day / title).resolve()
	if not directory.is_relative_to(root):
		raise ValueError(f"Preview path is outside {root}: {directory}")
	directory.mkdir(parents=True, exist_ok=True)
	return directory


def save_preview(
	directory: Path,
	original: ArticleData,
	result: ArticleData,
	chains: dict[str, list[str]],
	accepted: bool,
	plot_similarity: float | None = None,
) -> None:
	(directory / "description.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
	report = [
		f"Status: {'accepted' if accepted else 'rejected (output does not appear to be English)'}",
	]
	if plot_similarity is not None:
		report.append(f"Plot similarity score (first 1500 characters): {plot_similarity:.2f}")
	report.extend([
		"\nLanguage chains:",
		*(f"{section}: {' -> '.join(chain)}" for section, chain in chains.items()),
		"\nOriginal:",
		format_article(original),
		"\nTranslated:",
		format_article(result),
	])
	(directory / "preview.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
	logger.info("Saved preview to %s", directory)


def format_article(article: ArticleData) -> str:
	sections = [
		f"Title: {article.title}",
		*(
			f"\n{key}:\n" + (
				"\n".join(textwrap.fill(line, width=80) for line in value.split("\n"))
				if key in ("plot", "cast") else value
			)
			for key, value in article.content.items()
		),
		"\nInfobox:",
		json.dumps(article.infobox, ensure_ascii=False, indent=2),
	]
	return "\n".join(sections)
