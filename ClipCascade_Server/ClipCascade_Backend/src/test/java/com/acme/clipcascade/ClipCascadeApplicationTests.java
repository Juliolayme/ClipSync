package com.acme.clipcascade;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.TestPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@TestPropertySource(properties = {
        "spring.datasource.url=jdbc:h2:mem:clipcascade_p2s_test;DB_CLOSE_DELAY=-1;MODE=PostgreSQL",
        "app.p2p.enabled=false",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026"
})
class ClipCascadeApplicationTests {

    @Test
    void contextLoadsInP2SMode() {
    }
}
