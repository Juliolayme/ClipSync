package com.acme.clipcascade.service;

import java.util.Collection;
import java.util.List;
import java.util.UUID;

import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.repo.UserRepo;
import com.acme.clipcascade.utils.UserValidator;

@Service
public class MyUserDetailsService implements UserDetailsService {

    private static final int MAX_USERNAME_LENGTH = 255; // users.username in schema.sql

    private final UserRepo userRepo;
    private final BruteForceProtectionService bruteForceProtectionService;
    private final String impossiblePassword;

    MyUserDetailsService(
            UserRepo userRepo,
            BruteForceProtectionService bruteForceProtectionService,
            BCryptPasswordEncoder bCryptPasswordEncoder) {

        this.userRepo = userRepo;
        this.bruteForceProtectionService = bruteForceProtectionService;
        // The hash of a random value that is thrown away right here.
        this.impossiblePassword = bCryptPasswordEncoder.encode(UUID.randomUUID().toString());
    }

    @Override
    public UserDetails loadUserByUsername(String username) throws UsernameNotFoundException {
        // Nobody can have such a name, so an ordinary refusal gives nothing away.
        if (!UserValidator.isValidUsername(username) || username.length() > MAX_USERNAME_LENGTH) {
            throw new UsernameNotFoundException("User not found");
        }
        return userRepo.findById(username)
                .<UserDetails>map(user -> new UserPrincipal(
                        user,
                        bruteForceProtectionService))
                .orElseGet(() -> new NobodyByThatName(username, impossiblePassword, bruteForceProtectionService));
    }

    /**
     * Takes the place of an account that does not exist, so that wrong tries are counted, blocked,
     * timed and answered exactly as for a real one. No password matches it.
     */
    private record NobodyByThatName(
            String username, String password, BruteForceProtectionService protection) implements UserDetails {

        @Override
        public boolean isAccountNonLocked() {
            return protection.recordAndValidateUnknownName(username);
        }

        @Override
        public String getUsername() {
            return username;
        }

        @Override
        public String getPassword() {
            return password;
        }

        @Override
        public Collection<? extends GrantedAuthority> getAuthorities() {
            return List.of();
        }
    }

}
