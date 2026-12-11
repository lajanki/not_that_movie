import os
import pytest
from unittest.mock import patch, Mock

from bs4 import BeautifulSoup
from pytest_schema import schema

with patch("google.cloud.storage.Client"):
    from jobs import (
        document_extract,
        generate_movie,
        utils
    )
    from jobs.models import ArticleData



@pytest.fixture
def mock_soup():
    """Create a soup object from the local source html."""
    source_html = os.path.join(os.path.dirname(__file__), "mocks", "Alien.html")
    with open(source_html) as f:
          return BeautifulSoup(f.read(), "html.parser")


def test_get_title(mock_soup):
    """Test content parser for title."""
    assert document_extract.get_title(mock_soup) == "Alien"

def test_get_plot(mock_soup):
    """Test content parser for plot section."""
    expected = (
        "The commercial space tug Nostromo is returning to Earth with a seven-member crew in stasis: "
        "Captain Dallas, Executive Officer Kane, Warrant Officer Ripley, Navigator Lambert, "
        "Science Officer Ash, and engineers Parker and Brett. Detecting a transmission from a nearby moon, "
        "the ship's computer, Mother, awakens the crew. Per company policy requiring any potential distress "
        "signal be investigated, they land on the moon despite Parker's protests, sustaining damage "
        "from its atmosphere and rocky landscape. The engineers stay on board for repairs while Dallas, "
        "Kane, and Lambert investigate the terrain. They discover the signal originates from a derelict "
        "alien ship and enter it, losing contact with the Nostromo. Ripley deciphers part of the transmission, "
        "determining it as a warning, but cannot relay the information to those on the derelict ship."
        "\n\n"
        "Second paragraph."
        "\n\n"
        "Third paragraph."
    )

    assert document_extract.get_plot(mock_soup) == expected

def test_get_cast(mock_soup):
    """Test content parser for cast section."""
    expected = (
        "Tom Skerritt as Dallas, captain of the Nostromo. Skerritt had been approached early "
        "in the film's development, but declined as it did not yet have a director and had a very low budget. "
        "Later, when Scott was attached as director and the budget had been doubled, Skerritt accepted the role."
        "\n"
        "Sigourney Weaver as Ripley, the warrant officer aboard the Nostromo. Weaver, who had "
        "Broadway experience but was relatively unknown in film, impressed Scott, Giler, and Hill with her audition. "
        "She was the last actor to be cast for the film and performed most of her screen tests in-studio as the "
        "sets were being built. The role of Ripley was Weaver's first leading role in a motion "
        "picture and earned her nominations for a Saturn Award for Best Actress and a BAFTA award for "
        "Most Promising Newcomer to Leading Film Role."
    )
    
    assert document_extract.get_cast(mock_soup) == expected

def test_get_infobox(mock_soup):
    """Test content parser for infobox."""
    expected = {
        "Productioncompanies": "20th Century Fox\nBrandywine Productions",
        "Directed by": "Ridley\n Scott",
        "Distributed by": "20th Century Fox",
        "Release dates": "May 25, 1979 (1979-05-25) (United States)\nSeptember 6,\n1979 (1979-09-06) (United Kingdom)",
        "Running time": "116 minutes",
        "Countries": "United Kingdom\nUnited States",
        "Language": "English",
        "Budget": "$11 million",
        "Box office": "$184.7 million"
    }
    assert document_extract.get_movie_infobox(mock_soup) == expected

@pytest.mark.asyncio
async def test_translation_chain(mocker):
    """Test chained translation calls."""

    # Mock language chain generation to a fixed sequence
    mocker.patch(
        "jobs.utils.generate_language_chain",
        Mock(return_value=["en", "fr", "de", "en"])
    )

    mock_translate = mocker.AsyncMock(return_value=Mock(text="Translated content."))
    mocker.patch("jobs.generate_movie.translator.translate", mock_translate)

    article_data = ArticleData(
        title="A title",
        content={
            "plot": "Meaningful description. Extra context.",
            "cast": "Tom Skellick as Jack\nNick Hardfloor as The Hammer",
        },
        infobox={
            "key1": "value1",
            "key2": "value2"
        },
        metadata={},
        img={}
    )
    await generate_movie.generate_translation(article_data, 2)

    # Asserts translations calls made; each line is translated separately
    # with degraded (lowercased) text and sentences isolated on their own lines.
    # Note: order matters here.
    assert mock_translate.await_args_list == [
        # title
        mocker.call("a title", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en"),
        # infobox, line by line
        mocker.call("key1:value1", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en"),
        mocker.call("key2:value2", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en"),
        # plot, sentences separated to their own lines
        mocker.call("meaningful description.\nextra context.", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en"),
        # cast, line by line
        mocker.call("tom skellick as jack", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en"),
        mocker.call("nick hardfloor as the hammer", src="en", dest="fr"),
        mocker.call("translated content.", src="fr", dest="de"),
        mocker.call("translated content.", src="de", dest="en")
    ]

@pytest.mark.asyncio
async def test_translation_result(mocker):
    """Validate translation result.
    Non-content fields should not be modified.
    """

    def translate_side_effect(text, src=None, dest=None):
        # Custom side effect to return different translations based on input text.
        # Infobox lines are translated individually; return strings that can be
        # parsed back to key:value pairs. This prevents the newline_string_to_dict
        # helper from converting the mock translation to an empty dict.
        if "key1" in text:
            return Mock(text="translated_key1:Translated content.")
        if "key2" in text:
            return Mock(text="translated_key2:Translated content.")
        return Mock(text="Translated content.")

    mock_translate = mocker.AsyncMock(side_effect=translate_side_effect)
    mocker.patch("jobs.generate_movie.translator.translate", mock_translate)

    article_data = ArticleData(
        title="A title",
        content={
            "plot": "Meaningful description.",
            "cast": "Tom Skellick as Jack\nNick Hardfloor as The Hammer",
        },
        infobox={
            "key1": "value1",
            "key2": "value2"
        },
        metadata={
            "key": "value"
        },
        img={
            "url": "https://example.com/image.png"
        }
    )

    translation = await generate_movie.generate_translation(article_data, 2)

    assert translation == ArticleData(
        title="Translated content.",
        content={
            "plot": "Translated content.",
            # cast lines are translated individually and the line structure preserved
            "cast": "Translated content.\nTranslated content."
        },
        infobox={
            # output sentences are capitalized when reassembled
            "Translated_key1": "Translated content.",
            "Translated_key2": "Translated content."
        },
        metadata={
            "key": "value"
        },
        img={
            "url": "https://example.com/image.png"
        }
    )


@pytest.mark.parametrize(
    "url_title,expected",
    [
        ("The_Departed", "The Departed"),
        ("Braveheart", "Braveheart"),
        ("American_History_X", "American History X"),
        ("Capernaum_(film)", "Capernaum"),
        ("City_of_God_(2002_film)", "City of God"),
        ("It%27s_a_Wonderful_Life", "It's a Wonderful Life"),
        ("Hachi:_A_Dog%27s_Tale", "Hachi: A Dog's Tale"),
        ("Kill_Bill:_Vol._1", "Kill Bill: Vol. 1"),
        ("Howl%27s_Moving_Castle_(film)", "Howl's Moving Castle")
    ])
def test_title_formatting(url_title, expected):
    """Test transformation from url encoded title to an article title."""
    assert document_extract.format_title(url_title) == expected


def test_generate_language_chain():
    """Test language chain generation."""
    with patch("random.sample", return_value=["ht", "lo", "yo"]):
        chain = utils.generate_language_chain(3, "se", "en")

    assert chain == ["se", "ht", "lo", "yo", "en"]

def test_generate_language_chain_uses_lossy_pool():
    """Intermediary languages are distinct and drawn from the curated lossy pool."""
    chain = utils.generate_language_chain(4, "en", "en")

    assert chain[0] == "en"
    assert chain[-1] == "en"
    intermediaries = chain[1:-1]
    assert len(intermediaries) == 4
    assert len(set(intermediaries)) == 4
    assert set(intermediaries) <= set(utils.LOSSY_LANGUAGES)
    assert "en" not in intermediaries