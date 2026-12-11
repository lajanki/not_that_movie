import runpy
from unittest.mock import Mock, patch

import pytest

with patch("google.cloud.storage.Client"):
    from jobs import generate_movie, generate_person, preview


@pytest.mark.asyncio
@pytest.mark.parametrize("local_preview", [False, True])
@pytest.mark.parametrize("moderate", [False, True])
async def test_movie_prompt_moderation(mocker, tmp_path, local_preview, moderate):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    mocker.patch("jobs.utils.select_weighted_list_of_movie_names", return_value=["Example"])
    mocker.patch("jobs.document_extract.make_soup", return_value=Mock(select=Mock(return_value=[1])))
    mocker.patch("jobs.document_extract.format_title", return_value="Example")
    mocker.patch("jobs.document_extract.get_plot", return_value="Plot")
    mocker.patch("jobs.document_extract.get_cast", return_value="Cast")
    mocker.patch("jobs.document_extract.get_movie_infobox", return_value={})
    mocker.patch.object(generate_movie, "generate_translation", side_effect=lambda article, *args, **kwargs: article)
    events = []
    moderation = mocker.patch("jobs.create_image.save_prompt_moderation", side_effect=lambda prompt: events.append(("moderate", prompt)))
    template = mocker.patch("jobs.create_image.get_template_image", side_effect=lambda prompt: events.append(("image", prompt)) or b"image")
    image = mocker.patch.object(generate_movie, "create_image", side_effect=lambda prompt: events.append(("image", prompt)) or b"image")
    mocker.patch.object(generate_movie.gcs_utils, "upload", return_value=Mock(public_url="https://example.com/image.png"))

    await generate_movie.batch_translate_and_upload(1, preview=local_preview, moderate=moderate)

    used_image = template if local_preview else image
    prompt = used_image.call_args.args[0]
    if moderate:
        moderation.assert_called_once_with(prompt)
        assert events == [("moderate", prompt), ("image", prompt)]
    else:
        moderation.assert_not_called()
        assert events == [("image", prompt)]


@pytest.mark.asyncio
@pytest.mark.parametrize("local_preview", [False, True])
async def test_person_never_moderates(mocker, tmp_path, local_preview):
    mocker.patch.object(preview, "PREVIEW_ROOT", tmp_path)
    mocker.patch.object(generate_person, "get_people_list", return_value=["actor;Example"])
    mocker.patch.object(generate_person, "get_person_portrait_prompt", return_value="Portrait")
    mocker.patch("jobs.document_extract.make_soup")
    mocker.patch("jobs.document_extract.format_title", return_value="Example")
    mocker.patch("jobs.document_extract.get_description", return_value="Description")
    mocker.patch("jobs.document_extract.get_person_infobox", return_value={})
    mocker.patch.object(generate_movie, "generate_translation", side_effect=lambda article, *args, **kwargs: article)
    moderation = mocker.patch("jobs.create_image.save_prompt_moderation")
    mocker.patch("jobs.create_image.get_template_image", return_value=b"image")
    mocker.patch.object(generate_person, "create_image", return_value=b"image")
    mocker.patch("jobs.gcs_utils.upload", return_value=Mock(public_url="https://example.com/image.png"))

    await generate_person.batch_translate_and_upload(1, preview=local_preview)

    moderation.assert_not_called()


@pytest.mark.parametrize("kind", ["movie", "person"])
def test_moderation_cli(mocker, kind):
    movie = mocker.patch.object(generate_movie, "batch_translate_and_upload", new_callable=mocker.AsyncMock)
    person = mocker.patch.object(generate_person, "batch_translate_and_upload", new_callable=mocker.AsyncMock)
    mocker.patch("sys.argv", ["jobs.main", "--type", kind, "--preview", "--moderate"])

    if kind == "person":
        with pytest.raises(SystemExit) as error:
            runpy.run_module("jobs.main", run_name="__main__")
        assert error.value.code == 2
        person.assert_not_called()
        movie.assert_not_called()
    else:
        runpy.run_module("jobs.main", run_name="__main__")
        movie.assert_awaited_once_with(1, 2, preview=True, moderate=True)
        person.assert_not_called()
