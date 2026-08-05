from enum import Enum


ContentType = Enum("ContentType", ["PERSON", "MOVIE"])
Person = Enum("Person", ["ACTOR", "DIRECTOR"])
PlotTranslationLevel = Enum(
	"PlotTranslationLevel",
	{
		"SENTENCE": "sentence",
		"PARAGRAPH": "paragraph",
	}
)
