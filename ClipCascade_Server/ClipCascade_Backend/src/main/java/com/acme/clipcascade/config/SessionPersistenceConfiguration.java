package com.acme.clipcascade.config;

import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.ResultSet;
import java.time.Duration;
import java.util.EnumSet;

import javax.sql.DataSource;

import jakarta.servlet.DispatcherType;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.autoconfigure.web.ServerProperties;
import org.springframework.boot.context.properties.PropertyMapper;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.DependsOn;
import org.springframework.core.convert.support.GenericConversionService;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.ClassPathResource;
import org.springframework.core.serializer.support.DeserializingConverter;
import org.springframework.core.serializer.support.SerializationFailedException;
import org.springframework.core.serializer.support.SerializingConverter;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;
import org.springframework.session.web.http.CookieHttpSessionIdResolver;
import org.springframework.session.web.http.DefaultCookieSerializer;
import org.springframework.session.web.http.SessionRepositoryFilter;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

/** Session storage, on unless switched off. Boot's automatic store selection is deliberately disabled. */
@Configuration(proxyBeanMethods = false)
public class SessionPersistenceConfiguration {

    private static final Logger logger = LoggerFactory.getLogger(SessionPersistenceConfiguration.class);

    /** Every visit without a cookie leaves a session behind, so those before a sign-in are kept only briefly. */
    private static final Duration SIGNED_OUT_TIMEOUT = Duration.ofDays(1);

    @Bean
    InitializingBean sessionStorageInitializer(DataSource dataSource,
            @Value("${app.session.persistence.enabled:true}") boolean enabled) {
        return () -> {
            try (Connection connection = dataSource.getConnection()) {
                if (!enabled) {
                    // Do not let switching off and back on resurrect old authenticated sessions.
                    try (ResultSet tables = connection.getMetaData().getTables(
                            connection.getCatalog(), connection.getSchema(), null, new String[] { "TABLE" })) {
                        while (tables.next()) {
                            if ("SPRING_SESSION".equalsIgnoreCase(tables.getString("TABLE_NAME"))) {
                                new JdbcTemplate(dataSource).update("DELETE FROM SPRING_SESSION");
                                break;
                            }
                        }
                    }
                    return;
                }
                String database = connection.getMetaData().getDatabaseProductName();
                String platform = switch (database) {
                    case "H2" -> "h2";
                    case "PostgreSQL" -> "postgresql";
                    default -> throw new IllegalStateException(
                            "Persistent sessions support H2 and PostgreSQL, found: " + database);
                };
                // Use the framework's dialect-specific schema, made safe for repeated startups.
                String schema = new ClassPathResource("org/springframework/session/jdbc/schema-"
                        + platform + ".sql").getContentAsString(StandardCharsets.UTF_8)
                        .replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ")
                        .replace("CREATE UNIQUE INDEX ", "CREATE UNIQUE INDEX IF NOT EXISTS ")
                        .replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ")
                        .replace("PRINCIPAL_NAME VARCHAR(100)", "PRINCIPAL_NAME VARCHAR(255)");
                new ResourceDatabasePopulator(new ByteArrayResource(
                        schema.getBytes(StandardCharsets.UTF_8))).execute(dataSource);
            }
        };
    }

    @Configuration(proxyBeanMethods = false)
    @ConditionalOnProperty(name = "app.session.persistence.enabled", havingValue = "true", matchIfMissing = true)
    static class PersistentSessions {

        @Bean
        @DependsOn("sessionStorageInitializer")
        JdbcIndexedSessionRepository sessionRepository(DataSource dataSource,
                @Value("${server.servlet.session.timeout}") Duration timeout) {
            // Use independent transactions on the same JDBC connection source for session writes,
            // including when a request is changing an account in a JPA transaction.
            TransactionTemplate transactions = new TransactionTemplate(
                    new DataSourceTransactionManager(dataSource));
            transactions.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
            JdbcIndexedSessionRepository repository = new JdbcIndexedSessionRepository(
                    new JdbcTemplate(dataSource), transactions);
            // CustomAuthenticationSuccessHandler sets the configured time once someone signs in.
            repository.setDefaultMaxInactiveInterval(
                    timeout.isPositive() && timeout.compareTo(SIGNED_OUT_TIMEOUT) < 0 ? timeout : SIGNED_OUT_TIMEOUT);
            repository.setConversionService(sessionValues());
            // Explicit logout must also revoke sessions configured with no inactivity limit.
            repository.setDeleteSessionQuery("DELETE FROM SPRING_SESSION WHERE SESSION_ID = ?");
            return repository;
        }

        /**
         * A session written by another version of the server may not be readable any more. Its owner
         * then signs in again, instead of getting an error on every page.
         */
        private static GenericConversionService sessionValues() {
            DeserializingConverter reader = new DeserializingConverter();
            GenericConversionService values = new GenericConversionService();
            values.addConverter(Object.class, byte[].class, new SerializingConverter());
            values.addConverter(byte[].class, Object.class, bytes -> {
                try {
                    return reader.convert(bytes);
                } catch (SerializationFailedException ex) {
                    logger.info("Ignoring a saved session value that this version cannot read");
                    return null;
                }
            });
            return values;
        }

        @Bean
        FilterRegistrationBean<SessionRepositoryFilter<?>>
                persistentSessionFilter(JdbcIndexedSessionRepository repository, ServerProperties server) {
            DefaultCookieSerializer cookies = new DefaultCookieSerializer();
            cookies.setCookieName("JSESSIONID");
            cookies.setUseBase64Encoding(false);
            cookies.setUseHttpOnlyCookie(true);
            cookies.setSameSite("Lax");
            // Secure follows request.isSecure(), including a correctly configured HTTPS proxy.
            // The server.servlet.session.cookie settings apply as they do without saved sessions.
            var configured = server.getServlet().getSession().getCookie();
            PropertyMapper map = PropertyMapper.get().alwaysApplyingWhenNonNull();
            map.from(configured::getName).to(cookies::setCookieName);
            map.from(configured::getDomain).to(cookies::setDomainName);
            map.from(configured::getPath).to(cookies::setCookiePath);
            map.from(configured::getHttpOnly).to(cookies::setUseHttpOnlyCookie);
            map.from(configured::getSecure).to(cookies::setUseSecureCookie);
            map.from(configured::getMaxAge).asInt(Duration::toSeconds).to(cookies::setCookieMaxAge);
            map.from(configured::getSameSite).as(sameSite -> sameSite.attributeValue()).to(cookies::setSameSite);
            CookieHttpSessionIdResolver resolver = new CookieHttpSessionIdResolver();
            resolver.setCookieSerializer(cookies);
            SessionRepositoryFilter<?> filter =
                    new SessionRepositoryFilter<>(repository);
            filter.setHttpSessionIdResolver(resolver);
            FilterRegistrationBean<SessionRepositoryFilter<?>> registration =
                    new FilterRegistrationBean<>(filter);
            registration.setOrder(SessionRepositoryFilter.DEFAULT_ORDER);
            registration.setDispatcherTypes(EnumSet.of(
                    DispatcherType.REQUEST, DispatcherType.ASYNC, DispatcherType.ERROR));
            return registration;
        }
    }
}
