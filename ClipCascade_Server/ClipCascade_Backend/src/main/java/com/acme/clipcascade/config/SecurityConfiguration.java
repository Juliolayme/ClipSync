package com.acme.clipcascade.config;

import java.time.Duration;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;
import org.springframework.session.security.SpringSessionBackedSessionRegistry;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.security.authentication.AuthenticationProvider;
import org.springframework.security.authentication.dao.DaoAuthenticationProvider;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.core.session.SessionRegistryImpl;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.security.web.authentication.logout.SimpleUrlLogoutSuccessHandler;
import org.springframework.security.web.header.HeaderWriterFilter;
import org.springframework.security.web.header.writers.ReferrerPolicyHeaderWriter.ReferrerPolicy;
import org.springframework.security.web.header.writers.StaticHeadersWriter;
import org.springframework.security.web.session.HttpSessionEventPublisher;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.BruteForceProtectionService;
import com.acme.clipcascade.service.DeviceLinkService;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.LiveWebSocketService;
import com.acme.clipcascade.service.SignedInDevices;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

@Configuration
@EnableWebSecurity
public class SecurityConfiguration {
	private static final String LOGOUT_LOGIN_ID = SecurityConfiguration.class.getName() + ".logoutLoginId";

	private final UserDetailsService userDetailsService; // <- Spring Security UserDetailsService
	private final BCryptPasswordEncoder bCryptPasswordEncoder;
	private final BruteForceProtectionService bruteForceProtectionService;
	private final FacadeUserService facadeUserService;

	SecurityConfiguration(
			UserDetailsService userDetailsService,
			BCryptPasswordEncoder bCryptPasswordEncoder,
			BruteForceProtectionService bruteForceProtectionService,
			FacadeUserService facadeUserService) {

		this.userDetailsService = userDetailsService;
		this.bCryptPasswordEncoder = bCryptPasswordEncoder;
		this.bruteForceProtectionService = bruteForceProtectionService;
		this.facadeUserService = facadeUserService;
	}

	// SessionRegistry bean to store session information
	@Bean
	public SessionRegistry sessionRegistry(ObjectProvider<JdbcIndexedSessionRepository> repositories) {
		JdbcIndexedSessionRepository repository = repositories.getIfAvailable();
		return repository == null ? new SessionRegistryImpl()
				: new SpringSessionBackedSessionRegistry<>(repository);
	}

	// Ensures the SessionRegistry is notified of session lifecycle events
	@Bean
	public HttpSessionEventPublisher httpSessionEventPublisher() {
		return new HttpSessionEventPublisher();
	}

	/** Files and health checks belong to nobody, so they neither need nor leave a session. */
	@Bean
	@Order(1)
	public SecurityFilterChain sessionlessFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/assets/**", "/health", "/ping", "/server-identity")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	/** The page a scanned code opens. Its address holds a secret after the #, so nothing from elsewhere may run in it. */
	@Bean
	@Order(2)
	public SecurityFilterChain linkPageFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/link")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.headers(headers -> headers // Spring's own already forbid caching and frames.
						.referrerPolicy(referrer -> referrer.policy(ReferrerPolicy.NO_REFERRER))
						.contentSecurityPolicy(content -> content.policyDirectives("default-src 'self'; connect-src 'none'; "
								+ "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")))
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	/**
	 * The three requests of a phone that has no session yet. They need no CSRF token, because PhoneLinkFilter
	 * turns web pages away. Everything else under /device-links needs a sign-in, as below.
	 */
	@Bean
	@Order(3)
	public SecurityFilterChain phoneLinkFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/device-links/*/claim", "/device-links/*/finish", "/device-links/*/leave")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.csrf(AbstractHttpConfigurer::disable)
				.addFilterAfter(new PhoneLinkFilter(), HeaderWriterFilter.class)
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	/**
	 * The Share page and what it asks first. Its address can hold a secret after the #, so nothing from
	 * elsewhere may run in it.
	 */
	@Bean
	@Order(4)
	public SecurityFilterChain sharePageFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/share", "/share-info")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.csrf(AbstractHttpConfigurer::disable) // Nothing here changes anything.
				.addFilterAfter(new ShareFilter(), HeaderWriterFilter.class)
				.headers(headers -> headers
						.referrerPolicy(referrer -> referrer.policy(ReferrerPolicy.NO_REFERRER))
						.addHeaderWriter(new StaticHeadersWriter("Permissions-Policy",
								"camera=(self), microphone=(), geolocation=(), payment=(), usb=()"))
						.addHeaderWriter(SecurityConfiguration::writeShareContentPolicy))
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	/** 'self' does not cover WebSockets in every browser, so they are named with the address that was asked for. */
	private static void writeShareContentPolicy(HttpServletRequest request, HttpServletResponse response) {
		String host = request.getHeader("Host");
		String sockets = host != null && host.matches("[A-Za-z0-9.-]{1,253}(:\\d{1,5})?")
				? " ws://" + host + " wss://" + host : "";
		response.setHeader("Content-Security-Policy", "default-src 'self'; connect-src 'self'" + sockets
				+ "; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'");
	}

	/** The socket of the Share page. A login that is there already counts, but none is needed or made. */
	@Bean
	@Order(5)
	public SecurityFilterChain shareSocketFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/sharing")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.csrf(AbstractHttpConfigurer::disable) // ShareHandshake looks at the page it comes from.
				.addFilterAfter(new ShareFilter(), HeaderWriterFilter.class)
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.NEVER))
				.build();
	}

	/**
	 * What people without an account do with links, see docs/v1/HELD.md, section 6. The addresses of the two pages
	 * hold a secret after the #, so nothing from elsewhere may run in them.
	 */
	@Bean
	@Order(6)
	public SecurityFilterChain heldLinksFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/get", "/give", "/open/**")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.csrf(AbstractHttpConfigurer::disable) // No login counts here, and HeldLinksFilter turns other pages away.
				.addFilterAfter(new HeldLinksFilter(), HeaderWriterFilter.class)
				.headers(headers -> headers
						.referrerPolicy(referrer -> referrer.policy(ReferrerPolicy.NO_REFERRER))
						.addHeaderWriter(new StaticHeadersWriter("Permissions-Policy",
								"camera=(), microphone=(), geolocation=(), payment=(), usb=()"))
						.contentSecurityPolicy(content -> content.policyDirectives("default-src 'self'; object-src 'none'; "
								+ "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")))
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	/** What an app asks before it sends a password, see docs/v1/KEYS.md, section 4. */
	@Bean
	@Order(7)
	public SecurityFilterChain signInParametersFilterChain(HttpSecurity http) throws Exception {
		return http
				.securityMatcher("/sign-in-parameters", "/sign-in-parameters/new-account")
				.authorizeHttpRequests(authorize -> authorize.anyRequest().permitAll())
				.sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
				.build();
	}

	@Bean
	public SecurityFilterChain securityFilterChain(HttpSecurity http, SessionRegistry sessionRegistry,
			LiveWebSocketService liveWebSockets, DeviceLinkService deviceLinks, SignedInDevices signedInDevices,
			AccountKeys accountKeys, HeldFiles heldFiles,
			@Value("${server.servlet.session.timeout}") Duration sessionTimeout) throws Exception {
		var logoutRedirect = new SimpleUrlLogoutSuccessHandler();
		logoutRedirect.setDefaultTargetUrl("/login?logout");
		var signInFailed = new SignInFailureHandler(bruteForceProtectionService);
		return http
				.addFilterBefore(new OlderAppSignInFilter(accountKeys, signInFailed), UsernamePasswordAuthenticationFilter.class)
				.addFilterBefore(new PasswordChangedMeanwhileFilter(accountKeys), UsernamePasswordAuthenticationFilter.class)
				.authorizeHttpRequests((authorize) -> authorize
						.requestMatchers(
								"/login",
								"/logout",
								"/signup",
								"/captcha",
								"/help",
								"/donate")
						.permitAll() // <- Allow access to these URLs without authentication
						.anyRequest().authenticated()) // All other requests require authentication
				.formLogin(form -> form
						.loginPage("/login") // <- custom login URL
						.failureHandler(signInFailed) // <- Where to go if login fails
						.successHandler(
								new CustomAuthenticationSuccessHandler(
										bruteForceProtectionService,
										facadeUserService,
										signedInDevices,
										sessionTimeout))) // <- Custom authentication success handler
				.logout(logout -> logout
						.logoutUrl("/logout") // The URL to submit a logout request
						.addLogoutHandler((request, response, authentication) -> {
							var session = request.getSession(false);
							if (session != null) {
								request.setAttribute(LOGOUT_LOGIN_ID, session.getId());
							}
						})
						.logoutSuccessHandler((request, response, authentication) -> {
							// Spring Security has invalidated the HTTP session by this point.
							if (request.getAttribute(LOGOUT_LOGIN_ID) instanceof String loginId) {
								deviceLinks.endLogin(loginId);
								liveWebSockets.disconnectLogin(loginId);
							}
							if (authentication != null) {
								heldFiles.tidy(authentication.getName());
							}
							logoutRedirect.onLogoutSuccess(request, response, authentication);
						}))
				.sessionManagement(session -> session
						.sessionCreationPolicy(SessionCreationPolicy.ALWAYS) // Always create a new session
						.maximumSessions(-1) // Allow unlimited sessions
						.sessionRegistry(sessionRegistry) // Use the session registry
						.expiredSessionStrategy(new CustomExpiredSession())) // Custom expired session strategy
				.build();
	}

	@Bean
	public AuthenticationProvider authenticationProvider() {
		DaoAuthenticationProvider provider = new DaoAuthenticationProvider();
		provider.setPasswordEncoder(bCryptPasswordEncoder);
		provider.setUserDetailsService(userDetailsService);
		return provider;
	}
}
