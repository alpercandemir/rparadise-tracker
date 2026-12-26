package com.radioparadise.tracker.dto;

import static org.assertj.core.api.Assertions.assertThat;

import com.radioparadise.tracker.model.Song;
import org.junit.jupiter.api.Test;

class SongDetailsTest {
    @Test
    void linksToTheRadioParadiseSongPageOnlyWhenItsIdIsKnown() {
        Song fallbackLyrics = Song.builder().rpSongId(36639L).lyricsSource("https://lrclib.net/api/get/1").build();

        assertThat(SongDetails.from(fallbackLyrics).radioParadiseUrl())
                .isEqualTo("https://radioparadise.com/music/song/36639");
        assertThat(SongDetails.from(Song.builder().build()).radioParadiseUrl()).isNull();
    }
}
