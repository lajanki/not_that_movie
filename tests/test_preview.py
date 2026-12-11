import json
import runpy
from datetime import date
from difflib import SequenceMatcher
from unittest.mock import Mock, patch

import pytest

with patch("google.cloud.storage.Client"):
    from jobs import generate_movie, generate_person, gcs_utils, preview
    from jobs.models import ArticleData


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["movie", "person"])
@pytest.mark.parametrize("accepted", [True, False])
async def test_local_preview(mocker, tmp_path, kind, accepted, caplog):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    upload = mocker.patch.object(gcs_utils, "upload")
    image = mocker.patch("jobs.create_image.get_template_image", return_value=b"image")
    mocker.patch("jobs.utils.generate_language_chain", return_value=["en", "ja", "en"])
    text = "Original plot.\n\nSecond paragraph." if accepted else "日本語"
    mocker.patch.object(
        generate_movie.translator, "translate",
        new=mocker.AsyncMock(side_effect=lambda text, **kwargs: Mock(text=f"{text} changed")),
    )
    mocker.patch("jobs.document_extract.make_soup", return_value=Mock(select=Mock(return_value=[1])))
    mocker.patch("jobs.document_extract.format_title", return_value="Example")
    if kind == "movie":
        mocker.patch("jobs.utils.select_weighted_list_of_movie_names", return_value=["Example"])
        mocker.patch("jobs.document_extract.get_plot", return_value=text)
        mocker.patch("jobs.document_extract.get_cast", return_value="Cast")
        mocker.patch("jobs.document_extract.get_movie_infobox", return_value={})
        generator = generate_movie
        folder, field = "movies", "plot"
    else:
        mocker.patch.object(generate_person, "get_people_list", return_value=["actor;Example"])
        mocker.patch.object(generate_person, "get_person_portrait_prompt", return_value="Portrait")
        mocker.patch("jobs.document_extract.get_description", return_value=text)
        mocker.patch("jobs.document_extract.get_person_infobox", return_value={})
        generator = generate_person
        folder, field = "people", "description"

    remote_image = mocker.patch.object(generator, "create_image")
    await generator.batch_translate_and_upload(1, k=1, preview=True)

    directory = tmp_path / folder / date.today().isoformat() / "Example"
    result = json.loads((directory / "description.json").read_text(encoding="utf-8"))
    report = (directory / "preview.txt").read_text(encoding="utf-8")
    if accepted:
        assert result["content"][field] == "Original plot. changed changed\n\nSecond paragraph. changed changed"
    else:
        assert result["content"][field] == f"{text} changed changed"
    assert result["img"]["url"] == (directory / "image.png").as_uri()
    assert (directory / "image.png").read_bytes() == b"image"
    assert text in report
    assert result["content"][field] in report
    assert f"{field}: en -> ja -> en" in report
    assert f"Status: {'accepted' if accepted else 'rejected'}" in report
    if kind == "movie":
        score = SequenceMatcher(None, text[:1500], result["content"][field][:1500]).ratio()
        assert f"Plot similarity score (first 1500 characters): {score:.2f}" in report
        if accepted:
            assert f"Plot similarity score: {score:.2f}" in caplog.text
    else:
        assert "Plot similarity score" not in report
    upload.assert_not_called()
    remote_image.assert_not_called()
    image.assert_called_once()


@pytest.mark.asyncio
async def test_movie_similarity_uses_first_1500_characters(mocker, tmp_path):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    mocker.patch("jobs.create_image.get_template_image", return_value=b"image")
    mocker.patch("jobs.utils.select_weighted_list_of_movie_names", return_value=["Example"])
    mocker.patch("jobs.document_extract.make_soup", return_value=Mock(select=Mock(return_value=[1])))
    mocker.patch("jobs.document_extract.format_title", return_value="Example")
    original = "First line.\n" + "a" * 1500
    translated = "First line.\n" + "b" * 1500
    mocker.patch("jobs.document_extract.get_plot", return_value=original)
    mocker.patch("jobs.document_extract.get_cast", return_value="Cast")
    mocker.patch("jobs.document_extract.get_movie_infobox", return_value={})

    async def translate(article, k, chains):
        return article.model_copy(update={"content": {"plot": translated, "cast": "Cast"}})

    mocker.patch.object(generate_movie, "generate_translation", side_effect=translate)
    matcher = mocker.patch.object(generate_movie, "SequenceMatcher", wraps=SequenceMatcher)

    await generate_movie.batch_translate_and_upload(1, k=1, preview=True)

    matcher.assert_called_once_with(None, original[:1500], translated[:1500])
    report = (tmp_path / "movies" / date.today().isoformat() / "Example" / "preview.txt").read_text(encoding="utf-8")
    score = SequenceMatcher(None, original[:1500], translated[:1500]).ratio()
    assert f"Plot similarity score (first 1500 characters): {score:.2f}" in report


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["movie", "person"])
async def test_normal_generation_still_uploads(mocker, tmp_path, kind):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    upload = mocker.patch.object(gcs_utils, "upload", return_value=Mock(public_url="https://example.com/image.png"))
    mocker.patch("jobs.document_extract.make_soup", return_value=Mock(select=Mock(return_value=[1])))
    mocker.patch("jobs.document_extract.format_title", return_value="Example")
    mocker.patch("jobs.utils.generate_language_chain", return_value=["en", "ja", "en"])
    mocker.patch.object(
        generate_movie.translator, "translate",
        new=mocker.AsyncMock(side_effect=lambda text, **kwargs: Mock(text=text)),
    )
    if kind == "movie":
        mocker.patch("jobs.utils.select_weighted_list_of_movie_names", return_value=["Example"])
        mocker.patch("jobs.document_extract.get_plot", return_value="Original plot.")
        mocker.patch("jobs.document_extract.get_cast", return_value="Cast")
        mocker.patch("jobs.document_extract.get_movie_infobox", return_value={})
        generator = generate_movie
        folder = "movies"
    else:
        mocker.patch.object(generate_person, "get_people_list", return_value=["actor;Example"])
        mocker.patch.object(generate_person, "get_person_portrait_prompt", return_value="Portrait")
        mocker.patch("jobs.document_extract.get_description", return_value="Original description.")
        mocker.patch("jobs.document_extract.get_person_infobox", return_value={})
        generator = generate_person
        folder = "people"
    image = mocker.patch.object(generator, "create_image", return_value=b"image")

    await generator.batch_translate_and_upload(1, k=1)

    path = f"{folder}/{date.today().isoformat()}/Example"
    assert upload.call_count == 2
    assert upload.call_args_list[0].args == (b"image", f"{path}/image.png")
    assert upload.call_args_list[1].args[1] == f"{path}/description.json"
    assert json.loads(upload.call_args_list[1].args[0])["img"] == {"url": "https://example.com/image.png"}
    image.assert_called_once()
    assert image.call_args.args[0]
    assert list(tmp_path.iterdir()) == []


def test_preview_rejects_path_outside_temp(mocker, tmp_path):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    with pytest.raises(ValueError):
        preview.preview_directory("movies", "2026-01-01", "../../../outside")


def test_preview_wraps_plot_and_cast_without_changing_json(tmp_path):
    plot = "word " * 20 + "end\n\nSecond paragraph."
    cast = "x" * 81 + "\nSecond cast entry."
    article = ArticleData(
        title="Example",
        content={"plot": plot, "cast": cast, "description": "d" * 81},
        infobox={},
        metadata={},
        img={},
    )

    preview.save_preview(tmp_path, article, article, {}, True)

    report = (tmp_path / "preview.txt").read_text(encoding="utf-8")
    for section in report.split("\nOriginal:\n")[1].split("\nTranslated:\n"):
        plot_lines = section.split("\nplot:\n")[1].split("\ncast:\n")[0]
        cast_lines = section.split("\ncast:\n")[1].split("\ndescription:\n")[0]
        assert all(len(line) <= 80 for line in (plot_lines + "\n" + cast_lines).splitlines())
        assert "\n\nSecond paragraph." in plot_lines
        assert cast_lines == "x" * 80 + "\nx\nSecond cast entry.\n"
        assert "d" * 81 in section
    data = json.loads((tmp_path / "description.json").read_text(encoding="utf-8"))
    assert data["content"]["plot"] == plot
    assert data["content"]["cast"] == cast


@pytest.mark.parametrize("kind", ["movie", "person"])
def test_preview_cli_dispatch(mocker, kind):
    movie = mocker.patch.object(generate_movie, "batch_translate_and_upload", new_callable=mocker.AsyncMock)
    person = mocker.patch.object(generate_person, "batch_translate_and_upload", new_callable=mocker.AsyncMock)
    mocker.patch("sys.argv", ["jobs.main", "--type", kind, "--batch_size", "3", "--k", "4", "--preview"])

    runpy.run_module("jobs.main", run_name="__main__")

    expected, other = (movie, person) if kind == "movie" else (person, movie)
    if kind == "movie":
        expected.assert_awaited_once_with(3, 4, preview=True, moderate=False)
    else:
        expected.assert_awaited_once_with(3, 4, preview=True)
    other.assert_not_called()
