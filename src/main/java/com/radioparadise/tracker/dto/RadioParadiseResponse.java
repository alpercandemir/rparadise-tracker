package com.radioparadise.tracker.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Data;

@Data
public class RadioParadiseResponse {

    private Integer time;

    @JsonProperty("song_id")
    private Long rpSongId;

    @JsonProperty("duration")
    private Long durationMillis;

    /** Broadcast start as epoch milliseconds. */
    @JsonProperty("play_time")
    private Long playTimeMillis;
    private String artist;
    private String title;
    private String album;
    private String year;
    private String cover;

    @JsonProperty("cover_med")
    private String coverMed;

    @JsonProperty("cover_small")
    private String coverSmall;
}
