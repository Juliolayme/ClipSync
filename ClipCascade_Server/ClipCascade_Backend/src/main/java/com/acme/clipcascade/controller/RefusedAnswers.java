package com.acme.clipcascade.controller;

import java.util.Map;

import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import com.acme.clipcascade.model.Refused;

/** {"reason":"…"}, for every controller. */
@RestControllerAdvice
public class RefusedAnswers {

    @ExceptionHandler
    public ResponseEntity<Map<String, Object>> refused(Refused refused) {
        return answer(refused);
    }

    static ResponseEntity<Map<String, Object>> answer(Refused refused) {
        ResponseEntity.BodyBuilder answer = ResponseEntity.status(refused.status()).cacheControl(CacheControl.noStore())
                .contentType(MediaType.APPLICATION_JSON);
        if (refused.minutes() == 0) {
            return answer.body(Map.of("reason", refused.reason()));
        }
        return answer.header(HttpHeaders.RETRY_AFTER, String.valueOf(60 * refused.minutes()))
                .body(Map.of("reason", refused.reason(), "minutes", refused.minutes()));
    }
}
